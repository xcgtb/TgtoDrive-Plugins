'use strict';
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
const DISKS = { '115': '115 网盘', guangya: '光鸭云盘', '123': '123 云盘' };
const STATUS = { running: '检查中', success: '已完成', done: '已完成', pending: '待检查',
  failed: '检查失败', skipped: '已跳过', partial: '部分完成',
  no_update: '暂无更新', transferred: '已转存' };

// 读动作可安全重试；写入动作（pending_add 取走待添加也算写）
// 只在明确 busy 错误码时重试，超时/结果不明不盲重发。
const READ_ACTIONS = new Set(['list_subs', 'list_subs_patch', 'history', 'search_media', 'providers', 'edit_meta', 'get_settings']);
const BUSY_CODE_RE = /^(PLUGIN_BUSY|PLUGIN_LOCKED|RESOURCE_BUSY|BUSY)$/i;
const BUSY_TEXT_RE = /正在处理其他操作|正在运行|请稍候|稍后重试|busy/i;
function errCodeOf(e, msg) {
  // 错误码优先于文案：文案「操作暂不可用」但带 PLUGIN_BUSY
  // 也要重试；带非 busy 错误码时文案像 busy 也不重试。
  const token = /\b(PLUGIN_BUSY|PLUGIN_LOCKED|RESOURCE_BUSY)\b/i.exec(msg || '');
  if (token) return token[1].toUpperCase();
  const nodes = [e, e && e.data, e && e.error,
    e && e.response && e.response.data];
  for (const n of nodes) {
    if (n && typeof n === 'object') {
      const code = n.code != null ? n.code : n.error_code;
      if (code != null && String(code) !== '') return String(code);
    }
  }
  return '';
}
function isBusyRetry(action, e, msg) {
  const code = errCodeOf(e, msg);
  if (code) return BUSY_CODE_RE.test(code);
  return READ_ACTIONS.has(action) && BUSY_TEXT_RE.test(msg);
}
// 本体同一插件同时只处理一个操作：页面请求串行排队，撞上心跳/检查
// 正在跑时读动作自动等它结束再发，不弹红叉报错；写入动作只认
// PLUGIN_BUSY 类错误码重试（明确未执行），超时可能已提交不重发。
// 串行队列带优先级：用户操作优先于还未发出的预取/补充，
/// 已发出的宿主请求不能抢占（按钮显示等待提交）。
const LOW_ACTIONS = new Set(['list_subs_patch', 'providers',
  'edit_meta', 'pending_add']);
const callQueue = [];
let callRunning = false;
function callPriority(action) {
  if (LOW_ACTIONS.has(action)) return 2;
  return READ_ACTIONS.has(action) ? 1 : 0; // 写/搜索=用户操作优先
}
function pumpCalls() {
  if (callRunning || !callQueue.length) return;
  callQueue.sort((a, b) => a.pri - b.pri || a.seq - b.seq);
  const job = callQueue.shift();
  callRunning = true;
  job.run().then(job.resolve, job.reject).finally(() => {
    callRunning = false;
    pumpCalls();
  });
}
let callSeq = 0;
function call(action, payload, onStart) {
  if (payload == null) payload = {}; // 本体要求 payload 必须是对象，null 会被宿主层拒绝
  const run = async () => {
    if (onStart) { try { onStart(); } catch (e) { /* 按钮文案失败不挡请求 */ } }
    for (let i = 0; ; i++) {
      try { return await TTD.call(action, payload); }
      catch (e) {
        const msg = String((e && e.message) || e || '');
        const busy = isBusyRetry(action, e, msg);
        // 列表长时间遇忙时让出串行队列，由页面择时重试。
        if (busy && action === 'list_subs' && i >= 2) {
          throw Object.assign(new Error('后台任务运行中，请稍后刷新'), {code: 'PLUGIN_BUSY'});
        }
        if (busy && action === 'list_subs_patch' && callQueue.length) throw e;
        if (busy && i < 24) {
          // busy 重试缩短：500ms 起步，骨架期提示检查运行中
          if (!data) {
            const el = $('#cd-summary');
            if (el) el.textContent = '检查运行中，稍等…';
          }
          await new Promise((r) => setTimeout(r, 500));
          continue;
        }
        if (READ_ACTIONS.has(action) && /跨站|revision|版本|过期/.test(msg) && i < 1) {
          await new Promise((r) => setTimeout(r, 600));
          continue;
        }
        if (!READ_ACTIONS.has(action)
            && /timeout|timed out|超时|network|fetch|网络|连接中断|连接失败|abort/i.test(msg)) {
          throw new Error('请求超时，结果可能已提交，请先刷新或看追更记录核实，不要重复操作');
        }
        if (/正在处理其他操作|正在运行|请稍候|操作暂不可用/.test(msg)) {
          throw new Error(READ_ACTIONS.has(action)
            ? '上一项还在处理中，请稍等几秒再试'
            : '上一项还在处理中，结果未确认，请稍等后刷新核实，不要重复操作');
        }
        if (/跨站/.test(msg)) throw new Error('页面已过期，请下拉刷新或重新打开追更订阅再操作');
        throw e;
      }
    }
  };
  return new Promise((resolve, reject) => {
    callQueue.push({ run: run, resolve: resolve, reject: reject,
      pri: callPriority(action), seq: callSeq++ });
    pumpCalls();
  });
}

let tab = 'subs';
let subFilter = 'all', subQuery = '';
let data = null;
let settingsData = null; // 设置页单独读本地配置，不冒充订阅已加载
let historyData = null;
const openSeries = new Set();
async function readHistoryPages(view = 'overview') {
  const key = view === 'ledger' ? 'resource_ledger' : 'items';
  const first = await call('history', {view});
  const seen = new Set();
  let cursor = first.next;
  while (cursor && !seen.has(cursor)) {
    seen.add(cursor);
    const page = await call('history', {view, cursor});
    first[key].push(...page[key]);
    cursor = page.next;
  }
  first.next = '';
  return first;
}
// 记录展开状态按稳定键保存：自动/强制刷新重建 DOM 时不折叠、不闪
const histExpanded = new Set();
const histCandExpanded = new Set();
// 自动刷新/局部刷新状态：写操作进行中或刚完成时，自动刷新不覆盖本地结果
let refreshing = false, activeOps = 0, mutationSeq = 0, listSeq = 0;
let searchSeq = 0, searchTimer = null;
const AUTO_REFRESH_MS = 45000; // 45 秒，只刷订阅列表局部

const fmtTime = (v) => {
  if (!v) return '';
  const d = new Date(typeof v === 'number' && v < 1e12 ? v * 1000 : v);
  return isNaN(+d) ? String(v) : d.toLocaleString('zh-CN',
    { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
};
const fmtInterval = (m) => !m ? '默认间隔'
  : m % 1440 === 0 ? '每 ' + (m / 1440) + ' 天'
  : m % 60 === 0 ? '每 ' + (m / 60) + ' 小时' : '每 ' + m + ' 分钟';

function banner(s) {
  const el = $('#cd-banner');
  if (!s || s.token_saved) { el.hidden = true; return; }
  el.innerHTML = '<b>未填 OpenAPI 令牌</b>，请到实用工具「追更订阅」填写保存';
  el.hidden = false;
}

function posterSrc(u, size) {
  return u ? u.replace(/\/t\/p\/(original|w\d+)\//,
    '/t/p/' + (size || 'w342') + '/') : '';
}
function posterImg(u) {
  // 海报直接 w342（卡片尺寸够用），不再先拉原图
  return u ? '<img loading="lazy" decoding="async" referrerpolicy="no-referrer" data-poster="' +
    esc(u) + '" src="' + esc(posterSrc(u, 'w342')) + '" alt="">' : '';
}
function updateSummary() {
  if (tab === 'settings') { $('#cd-summary').textContent = '插件设置'; return; }
  if (tab === 'history') {
    $('#cd-summary').textContent = histFilter === 'ledger'
      ? '资源账本 · 转存与积分明细' : '追更记录 · 检查与转存进度';
    return;
  }
  const subs = (data && data.subs) || [];
  const stopped = subs.filter((x) => x.finished_stopped).length;
  const on = subs.filter((x) => x.enabled && !x.finished_stopped).length;
  const paused = subs.length - on - stopped;
  const waiting = subs.filter((x) => x.enabled && !x.finished_stopped && x.pending_sources?.length).length;
  const checked = data && data.checked_at
    ? ' · 最近核对 ' + fmtTime(data.checked_at) : '';
  const failed = data && data.patch_failed
    ? ' · 更新失败，显示最近核对信息'
    : data && data.inventory_incomplete ? ' · 库存待核对' : '';
  $('#cd-summary').textContent = subs.length
    ? on + ' 部追更中' + (waiting ? ' · ' + waiting + ' 部待续查' : '') + (stopped ? ' · ' + stopped + ' 部已完结停止' : '') +
      (paused ? ' · ' + paused + ' 部已暂停' : '') + checked + failed
    : '还没有订阅' + checked + failed;
}
const fmtNextEp = (x) => {
  const ne = x && x.next_episode;
  if (!ne || x.media_type === 'movie' || x.finished_stopped || x.finished_confirmed) return '';
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(ne.air_date || ''));
  if (!m) return '';
  const d = new Date(ne.air_date + 'T00:00:00Z');
  const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
  if (isNaN(+d) || d.toISOString().slice(0, 10) !== ne.air_date || ne.air_date < today) return '';
  const season = Number(ne.season);
  let first = Number(ne.episode);
  const end = Number(ne.episode_end || first);
  if (!season || !first || (Number(x.season) && +x.season !== season)) return '';
  for (const t of x.targets || []) {
    if (+t.have_season > season) return '';
    const have = Math.max(Number(t.have_seasons?.[season]) || 0,
      (+t.have_season || 1) === season ? Number(t.have_ep) || 0 : 0);
    if (have >= first && ne.air_date > today) return '';
    if (+t.have_season === season && t.season_total && end > +t.season_total) return '';
    first = Math.max(first, have + 1);
  }
  if (first > end) return '';
  const when = (m[1] === today.slice(0,4) ? '' : m[1] + '-')
    + m[2] + '-' + m[3] + ' 周' + '日一二三四五六'[d.getUTCDay()];
  const ep = 'S' + String(season).padStart(2, '0') + 'E' + first + (end > first ? '–E' + end : '');
  return '<div class="cd-meta cd-next-ep" title="下次更新参考 TMDB 播出日期，资源上线时间可能不同">' +
    '<span>预计播出 ' + esc(when) + '</span><strong>' + esc(ep) + '</strong></div>';
};
function checkHint(x) {
  if (!x.enabled || x.finished_stopped || data?.settings?.enabled === false) return '';
  let hint = '';
  if (x.status === 'running') hint = '正在检查';
  else if (x.pending_sources?.length) hint = '待续查 · ' + x.pending_sources.join('、');
  else if (x.next_check_due || (x.next_check_at && Date.parse(x.next_check_at) <= Date.now())) {
    hint = '等待下一轮检查';
  } else if (x.next_check_at && Number.isFinite(Date.parse(x.next_check_at))) {
    hint = '预计检查 ' + fmtTime(x.next_check_at);
  }
  return hint ? '<div class="cd-meta">' + esc(hint) + '</div>' : '';
}
let idleDays = 7;
function isIdle(x) {
  if (!x.enabled || data?.settings?.enabled === false || isFinished(x) || x.pending_finish ||
      x.pending_sources?.length || x.status === 'failed' || x.status === 'running' ||
      (x.targets || []).some(t => t.waiting_eps?.length)) return false;
  const ne = x.next_episode;
  const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0,10);
  if (ne?.air_date > today && !(x.targets || []).some(t => t.missing_eps?.length)
      && (ne.episode === 1 || (x.targets || []).every(t =>
        t.have_season === ne.season && t.have_ep >= ne.episode - 1))) return false;
  return (x.idle_checks?.days || 0) >= idleDays;
}
function isFinished(x) {
  return !!(x.finished_stopped || x.finished_confirmed) &&
    !(x.targets || []).some(t => t.missing_eps?.length || t.waiting_eps?.length);
}
function cardHtml(x) {
  const _tgts = x.targets || [];
  const _someComplete = _tgts.length > 1
    && _tgts.some((t) => t.have_complete)
    && !_tgts.every((t) => t.have_complete);
  const state = x.finished_stopped && isFinished(x) ? ['已完结 · 已停更', '']
    : !x.enabled ? ['已暂停', '']
    : isFinished(x) ? ['已完结 · 继续洗版', ' on']
    : x.pending_finish ? ['已集齐 · 等待确认完结', ' on']
    : _someComplete ? ['部分网盘已集齐，继续追更', ' on']
    : x.status === 'failed' ? ['检查失败', ' warn']
    : x.status === 'running' ? ['检查中', ' busy'] : ['追更中', ' on'];
  const badges = '' +
    (x.targets || []).map((t) =>
      '<span class="cd-badge">' + esc(DISKS[t.provider] || t.provider) + ' · ' +
      (t.have_ep > 0
        ? (x.media_type === 'movie' ? '正片 · 全集'
          : '已到 ' + (t.have_season ? 'S' + String(t.have_season).padStart(2, '0') + 'E' + t.have_ep + (t.season_total ? '/' + t.season_total : '') : '第 ' + t.have_ep + ' 集')) +
          (x.media_type === 'movie' ? '' : t.have_complete_unknown && !t.season_total ? ' · 资源标注全集 · 集数待核实' : t.have_complete ? ' · 全集' : '')
          + ((t.missing_eps || []).length ? ' · 缺 E' + t.missing_eps.join('、E') : '')
          + ((t.waiting_eps || []).length ? ' · 等待落地 E' + t.waiting_eps.join('、E') : '')
        : t.have_complete_unknown ? '资源标注全集 · 集数待核实'
        : t.have_complete ? '全集' : t.season_total && t.have_season
          ? '第 ' + Number(t.have_season) + ' 季 · 共 ' + Number(t.season_total) + ' 集' : '暂无转存') + '</span>').join('');
  const idle = subFilter === 'idle' && x.idle_checks;
  const meta = (idle ? '<div class="cd-meta cd-idle-info">' +
    esc(idle.days + ' 天未转存 · 已查 ' + idle.count + ' 轮') + '</div>' +
    '<div class="cd-meta">' + esc('最近 ' + fmtTime(idle.last) + ' · ' +
      (idle.sources || []).join('、')) + '</div>' : '') + (x.progress_pending
      ? '<div class="cd-meta">进度核对中</div>' : '')
    + checkHint(x);
  return '<article class="cd-card' + (x.enabled ? '' : ' off') +
    '" data-sub-id="' + x.id + '">' +
    '<div class="cd-poster" data-poster-sub="' + x.id + '" role="button" tabindex="0" ' +
    'title="查看《' + esc(x.title) + '》的追更记录" aria-label="查看《' +
    esc(x.title) + '》的追更记录"><span class="cd-state' + state[1] + '"><i></i>' + state[0] + '</span>' +
    '<span class="cd-type">' + (x.media_type === 'movie' ? '电影' : '剧集') + '</span>' + esc(x.title) +
    posterImg(x.poster_url) + '</div>' +
    '<div class="cd-info"><div class="cd-title">' + esc(x.title) +
    (x.year ? '<span class="cd-year">' + esc(x.year) + '</span>' : '') + '</div>' +
    '<div class="cd-badges">' + badges + '</div>' + fmtNextEp(x) + meta +
    '<div class="cd-card-actions">' +
    '<button type="button" class="cd-btn small soft" data-act="check" data-id="' + x.id + '">立即检查</button>' +
    '<button type="button" class="cd-btn small" data-act="edit" data-id="' + x.id + '">编辑</button>' +
    '<span class="cd-more-wrap"><button type="button" class="cd-btn small" data-act="more" data-id="' + x.id + '" aria-label="更多操作">···</button>' +
    '<span class="cd-menu" hidden>' +
    '<button type="button" data-act="toggle" data-id="' + x.id + '">' + (x.finished_stopped || !x.enabled ? '继续追更' : '暂停追更') + '</button>' +
    '<button type="button" data-act="clear" data-id="' + x.id + '">清除转存记录</button>' +
    '<button type="button" class="danger" data-act="delete" data-id="' + x.id + '">取消订阅</button>' +
    '</span></span></div></div></article>';
}
function renderSubs() {
  const subs = (data && data.subs) || [];
  updateSummary();
  if (!subs.length) {
    $('#cd-main').innerHTML = '<div class="cd-empty"><strong>还没有订阅</strong>' +
      '详情页点「追更订阅」，或点「添加订阅」搜索添加。' +
      '<span class="cd-empty-hint">本体里有、这里为空：先刷新，再确认令牌已保存。</span></div>';
    return;
  }
  const q = subQuery.trim().toLowerCase();
  const shown = subs.filter((x) =>
    (subFilter === 'all' || (subFilter === 'paused' ? (!x.enabled && !x.finished_stopped)
      : subFilter === 'idle' ? isIdle(x)
      : subFilter === 'finished' ? isFinished(x) && (x.enabled || x.finished_stopped)
      : (x.media_type || 'tv') === subFilter)) &&
    (!q || String(x.title || '').toLowerCase().includes(q)));
  const bulk = subFilter === 'finished' && shown.length;
  $('#cd-main').innerHTML = shown.length
    ? (bulk ? '<div class="cd-bulk-bar"><span>已完结 · ' + shown.length +
        ' 部</span><button type="button" id="cd-bulk-open" class="cd-btn small">批量取消订阅</button></div>' : '') +
      '<div class="cd-grid">' + shown.map(cardHtml).join('') + '</div>'
    : subFilter === 'idle' ? '<div class="cd-empty"><strong>暂无连续 ' + idleDays +
      ' 天未转存的订阅</strong>检查记录不足、尚未开播、已暂停和已完结的订阅不会列入。</div>'
    : '<div class="cd-empty"><strong>没有符合的订阅</strong>换个筛选或搜索词试试。</div>';
  if (bulk) $('#cd-bulk-open').addEventListener('click', () => chooseFinished(shown));
}
// 操作后只换这一张卡，不整页重拉、不动其他卡片/海报/滚动位置
function replaceCard(x) {
  if (tab === 'subs' && ['paused', 'finished', 'idle'].includes(subFilter)) { renderSubs(); return; }
  updateSummary();
  const el = root.querySelector('[data-sub-id="' + x.id + '"]');
  if (!el || tab !== 'subs') { if (tab === 'subs') renderSubs(); return; }
  const tmp = document.createElement('div');
  tmp.innerHTML = cardHtml(x);
  el.replaceWith(tmp.firstElementChild);
}
function removeCard(id) {
  const el = root.querySelector('[data-sub-id="' + id + '"]');
  if (el) el.remove();
  updateSummary();
  if (subFilter === 'finished' || !((data && data.subs) || []).length || !root.querySelector('.cd-card')) renderSubs();
}
// 首次加载骨架屏（已有数据时刷新不再闪骨架）
function skeletonHtml(kind) {
  if (kind === 'logs') {
    return '<div class="cd-skel" role="status" aria-label="正在加载记录">' +
      '<div class="cd-skel-log"><i></i><i></i></div>'.repeat(5) + '</div>';
  }
  return '<p class="cd-hint" role="status">加载中，检查运行中时稍等…</p>' +
    '<div class="cd-grid cd-skel" role="status" aria-label="正在加载订阅">' +
    ('<div class="cd-skel-card"><span class="cd-skel-poster"></span>' +
     '<span class="cd-skel-lines"><i></i><i></i><i></i></span></div>').repeat(6) +
    '</div>';
}
// 弹窗开着 / 正在输入 / ···菜单开着时，自动刷新一律跳过不打扰
function isEditing() {
  if (!$('#cd-modal').hidden) return true;
  const a = root.activeElement || document.activeElement;
  if (a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName || '')) return true;
  if (a && a.isContentEditable) return true;
  return !!root.querySelector('.cd-menu:not([hidden])');
}

async function toggle(btn, idArg) {
  const id = idArg || Number(btn.dataset.id || btn.dataset.toggle);
  const sub = (data.subs || []).find((x) => x.id === id);
  if (!sub) return;
  const next = sub.finished_stopped ? true : !sub.enabled;
  btn.disabled = true;
  activeOps++;
  try {
    const r = await call('toggle_sub', { id: id, enabled: next });
    sub.enabled = r.enabled;
    if (next && sub.finished_stopped) {
      sub.finished_stopped = false;
      sub.finished_confirmed = false;
    }
    mutationSeq++;
    replaceCard(sub);
    TTD.notify('《' + sub.title + '》' + r.message, 'success');
  } catch (e) {
    TTD.notify(e.message || '操作失败', 'error');
    btn.disabled = false;
  } finally { activeOps--; }
}

// ---- 追更记录无新集合并：连续无新集条目汇总一行，有变化/失败单独显示 ----
// 单轮消息里的多处「无新集」也折成一句，完整原文在展开详情里保留。
function runSegments(msg) {
  return String(msg || '').replace(/^追更完成：/, '')
    .split(/[；\n]/).map((x) => x.trim()).filter(Boolean);
}
function isNoNewSeg(seg) {
  return /无新集|无候选，跳过|已暂停，跳过|没有需要补转的新集|无到期订阅跳过|未到检查间隔|栖影联动已关闭|均未查|没有订阅/.test(seg) ||
    /^栖影联动子预算 \d+\/\d+$/.test(seg) || /^栖影积分余额/.test(seg);
}
function summarizeRun(r) {
  const segs = runSegments(r && r.message);
  const keep = segs.filter((x) => !isNoNewSeg(x));
  const n = segs.length - keep.length;
  return { keep: keep, noNew: n, total: segs.length,
    summary: keep.length
      ? keep.join('；') + (n ? '；另 ' + n + ' 处无新集' : '')
      : '暂无新集' + (n > 1 ? '（' + n + ' 处）' : '') };
}
function isNoNewRun(r) {
  const sm = summarizeRun(r);
  return !r.drill && sm.total > 0 && sm.keep.length === 0;
}
function isNoNewBody(b) {
  if (b.transferred_count) return false;
  if (b.status === 'no_update' || b.status === 'skipped') return true;
  return (!b.status || b.status === 'success') &&
    /无新|没有.*新|暂无更新|无更新|未发现/.test(b.message || '');
}
// 连续同类（无新集）条目归一组；有变化/失败的条目自成一组、打断合并
function groupConsecutive(list, pred) {
  const out = [];
  for (const item of list) {
    const last = out[out.length - 1];
    const kind = pred(item);
    if (kind && last && last.kind === kind) last.items.push(item);
    else out.push({ kind, items: [item] });
  }
  return out;
}

let histFilter = 'all';
let histLimit = 100;
let ledgerSource = '全部';
let ledgerLimit = 20;
const ledgerExpanded = new Set();
let histSub = null; // 点海报指定剧集：{id, title}，只看该剧记录
function histMatchesSub(it) {
  if (!histSub) return true;
  if (it.subscription_id != null) return String(it.subscription_id) === String(histSub.id);
  if (it.series || (data?.subs || []).filter(x => x.title === histSub.title).length > 1) return false;
  const st = it.stats || {};
  if (it.kind === 'ledger') {
    return (it.ledger || {}).subscription_id === histSub.id ||
      (it.ledger?.subscription_id != null ? String(it.ledger.subscription_id) === String(histSub.id)
        : it.title === histSub.title);
  }
  if (it.kind === 'body') return it.subscription_id != null
    ? String(it.subscription_id) === String(histSub.id) : it.title === histSub.title;
  if ((st.titles || []).length) return st.titles.includes(histSub.title);
  return String(it.message || '').includes('《' + histSub.title + '》');
}
function openSubHistory(id) {
  const x = ((data && data.subs) || []).find((v) => v.id === id);
  if (!x) return;
  histSub = { id: x.id, title: x.title };
  ledgerSource = '全部';
  ledgerLimit = 20;
  histFilter = 'all';
  const btn = root.querySelector('[data-tab="history"]');
  if (btn) btn.click();
}
// 按剧分组 + 同轮合并：候选明细、栖影账本只并入真正属于
// 该轮的追更一条，展开只出一张统一表，不分段、不串轮。
function histAt(it) {
  const v = it && it.at;
  const n = typeof v === 'number' ? (v < 1e12 ? v : v / 1000)
    : Date.parse(v) / 1000;
  return isNaN(n) ? 0 : n;
}
function histTitlesOf(it) {
  const st = it.stats || {};
  if (it.kind === 'chase') {
    if ((st.titles || []).length) return st.titles.slice();
    const m = String(it.message || '').match(/《(.+?)》/g) || [];
    return [...new Set(m.map((x) => x.slice(1, -1)))];
  }
  const id = it.subscription_id ?? it.ledger?.subscription_id;
  const sub = id != null && (data?.subs || []).find((x) => String(x.id) === String(id));
  if (sub?.title) return [sub.title];
  if (it.title && it.title !== '到期检查' &&
      !/^(订阅(\s*#?\s*\d+)?|本体检查|追更检查|全局检查|其他记录|栖影解锁)$/.test(it.title.trim())) {
    return [it.title.trim()];
  }
  return [];
}
function mergeHistRounds(items) {
  // 仅兼容旧版数据。新版主列表不拼接独立回执。
  const seenIds = new Set();
  const chases = items.filter((it) => it.kind === 'chase')
    .sort((a, b) => histAt(b) - histAt(a))
    .filter((c) => {
      if (c.id && seenIds.has(c.id)) return false;
      if (c.id) seenIds.add(c.id);
      return true;
    })
    .map((it) => ({ ...it, mergedBody: [], mergedLedger: [] }));
  const restAll = items.filter((it) => it.kind !== 'chase');
  const pairs = [];
  for (const it of restAll) {
    const title = histTitlesOf(it)[0];
    const t = histAt(it);
    if (!title || !t) continue;
    const sameName = (data?.subs || []).filter((x) => x.title === title);
    if (sameName.length > 1) continue;
    for (const c of chases) {
      if (!histTitlesOf(c).includes(title)) continue;
      const start = histAt(c);
      if (!start) continue;
      let end = histAt({ at: c.finished_at || c.updated_at }) || start;
      if (end < start) end = start;
      if (c.subscription_id != null && String(c.subscription_id) !==
          String(it.subscription_id ?? it.ledger?.subscription_id)) continue;
      const winStart = end > start ? start : start - 2;
      const winEnd = end > start ? end : start + 2;
      if (t < winStart || t > winEnd) continue;
      const dist = t < start ? start - t : t > end ? t - end : 0;
      pairs.push({ it, c, title, dist, t, start });
    }
  }
  pairs.sort((a, b) => a.dist - b.dist ||
    Math.abs(a.t - a.start) - Math.abs(b.t - b.start) || a.t - b.t);
  const assigned = new Set();
  const slots = new Set();
  for (const { it, c, title } of pairs) {
    if (assigned.has(it)) continue;
    const slot = [c.id || c.at, title, it.kind,
      it.kind === 'ledger' ? (it.ledger?.target || '') : ''].join('|');
    if (slots.has(slot)) continue;
    slots.add(slot);
    assigned.add(it);
    (it.kind === 'body' ? c.mergedBody : c.mergedLedger)
      .push({ ...it, title });
    c.changed = !!(c.changed || it.changed);
  }
  const rest = restAll.filter((it) => !assigned.has(it));
  return chases.concat(rest).sort((a, b) =>
    histAt(b) - histAt(a) ||
    histAt({ at: b.finished_at }) - histAt({ at: a.finished_at }));
}
function expandHistByTitle(items) {
  const out = [];
  for (const it of items) {
    if (it.series) {
      out.push({...it, _onlyTitle:it.title || ''});
      continue;
    }
    const titles = histTitlesOf(it);
    if (it.kind === 'chase' && titles.length > 1) {
      for (const t of titles) {
        if (histSub && histSub.title !== t) continue;
        const mergedBody = (it.mergedBody || []).filter((b) => histTitlesOf(b).includes(t));
        const mergedLedger = (it.mergedLedger || []).filter((e) => e.title === t);
        const rows = (it.stats?.rows || []).filter((r) => r.title === t);
        const changed = !rows.length || ['running', 'failed'].includes(it.status) ? it.changed
          : rows.some((r) => /^(转存|洗版|失败|本体已转)/.test(r.result) || r.points > 0)
            || mergedBody.some((b) => b.changed) || mergedLedger.length > 0
            || (it.stats?.timeout_titles || []).includes(t);
        out.push({ ...it, _onlyTitle: t, mergedBody, mergedLedger, changed });
      }
    } else out.push({ ...it, _onlyTitle: histSub ? histSub.title
      : titles[0] || '' });
  }
  return out;
}
const onlyTitleOf = (it) => it.series ? it.title : histSub ? histSub.title : it._onlyTitle;
// 概览只一行；展开只一张表，不重复贴原文
function receiptSummary(details) {
  const receipts = details.filter((d) => d.status === '已转存' || d.actual_points != null);
  if (!receipts.length) return '';
  const actual = receipts.filter((d) => d.actual_points != null);
  if (!actual.length) return receipts.every((d) => d.owned) ? '已解锁' : '扣分未确认';
  return '实扣 ' + actual.reduce((n, d) => n + d.actual_points, 0) + ' 分' +
    (actual.length !== receipts.length ? ' · 部分未确认' : '');
}
function histSummary(it) {
  if (it.status === 'running') {
    const m = /正在查(\d+路来源（[^）]+）)/.exec(it.message || '');
    return m ? '检查中，正在查' + m[1] + '…' : '检查中，正在查来源…';
  }
  if (it.status === 'failed' && /已中断|超过5分钟/.test(it.message || '')) return '检查失败 · 已中断，请重新检查';
  const st = it.stats || {};
  const onlyTitle = onlyTitleOf(it);
  if (onlyTitle && it.kind === 'chase') {
    const timedOut = (st.timeout_titles || []).includes(onlyTitle);
    const incomplete = '部分来源超时未查全';
    const rows = (st.rows || []).filter((r) => r.title === onlyTitle);
    if (rows.length) {
      const done = rows.filter((r) => /^(转存|洗版)/.test(r.result));
      const failed = rows.filter((r) => r.result === '失败');
      const cand = rows.reduce((n, r) => n + (r.candidates || 0), 0);
      const pts = rows.reduce((n, r) => n + (r.points || 0), 0);
      const result = done.length
        ? [...new Set(done.map((r) => r.result))].join('、') + ' · ' + pts + '分' +
          (failed.length ? ' · 部分失败' : '')
        : failed.length ? '检查失败 · 候选' + cand
        : timedOut ? incomplete + ' · 候选' + cand
        : '无新集 · 候选' + cand + ' · 0分';
      return timedOut && (done.length || failed.length)
        ? result + ' · ' + incomplete : result;
    }
    if (timedOut) return incomplete;
    const note = (st.notes || []).find((n) =>
      n.includes('《' + onlyTitle + '》'));
    if (note) return note.replace('《' + onlyTitle + '》', '');
  }
  if (st.summary) return it.status === 'partial'
    ? st.summary + ' · 部分失败' : st.summary;
  if (it.kind === 'ledger') {
    const e = it.ledger || {};
    return (e.state || (e.transferred ? '已转存' : '待转存')) + ' · ' +
      (e.charge || (e.points || 0) + '分');
  }
  if (it.kind === 'body') {
    return [STATUS[it.status] || it.status || '',
      '候选' + (st.candidates || 0),
      st.transferred ? '转存' + st.transferred : '',
      receiptSummary(it.details || [])].filter(Boolean).join(' · ');
  }
  return summarizeRun(it).summary;
}
function histTable(head, rows) {
  if (!rows.length) return '';
  const pages = head.length === 5 && rows.length > 5;
  return '<div class="cd-table-wrap" data-cols="' + head.length + '"><table class="cd-table"><thead><tr>' +
    head.map((h) => '<th>' + esc(h) + '</th>').join('') +
    '</tr></thead><tbody>' + rows.map((r, i) => '<tr' + (pages && i >= 5 ? ' hidden' : '') + '>' +
      r.map((c, k) => '<td aria-label="' + esc(head[k]) + '">' + c + '</td>').join('') +
      '</tr>').join('') + '</tbody></table>' +
    (pages ? '<nav class="cd-pager" aria-label="候选翻页"><button type="button" disabled>上一页</button>' +
      '<output>1 / ' + Math.ceil(rows.length / 5) + '</output><button type="button">下一页</button></nav>' : '') + '</div>';
}
function resultCell(result, reason) {
  const cls = /失败/.test(result) ? ' bad' : /^(转存|洗版|已转存$|已提交离线|本体已转)/.test(result) ? ' ok' : '';
  return '<span class="cd-res' + cls + '">' + esc(result) + '</span>' +
    (reason ? '<small>' + esc(reason) + '</small>' : '');
}
function histDetail(it, titles, types, histKey) {
  const st = it.stats || {};
  const rows = [];
  const notes = [];
  const receipts = [];
  const byTransfer = new Map();
  const sources = new Set();
  const transferKey = (disk, episode) => String(disk).replace(/\s+/g, '') + '|' +
    String(episode).replace(/整包/g, '').replace(/[–—]/g, '-')
      .replace(/E0+(?=\d)/g, 'E');
  const addLedger = (entry) => {
    const e = entry.ledger || entry;
    const isMovie = e.movie || types[e.subscription_id] === 'movie';
    const ep = isMovie ? '正片' : e.episode_text ? e.episode_text
      : e.complete_unknown ? '全集（集数未知）'
      : e.episode > 0 ? (e.season
        ? 'S' + String(e.season).padStart(2, '0') + 'E' + e.episode
        : 'E' + e.episode) : '集数未知';
    const disk = DISKS[e.target] || e.target || '';
    const matching = byTransfer.get(transferKey(disk, ep));
    if (matching && e.transferred && disk && ep !== '集数未知') {
      byTransfer.delete(transferKey(disk, ep));
      if (e.charge) matching[2] = esc(e.charge);
      if (e.quality) matching[1] += ' · ' + esc(e.quality);
      if (e.sharer && !matching[1].includes(esc(e.sharer))) matching[1] += ' · 分享者 ' + esc(e.sharer);
      return;
    }
    rows.push([esc('栖影'),
      esc([DISKS[e.target] || e.target || '—', ep, e.quality,
        e.sharer ? '分享者 ' + e.sharer : ''].filter(Boolean).join(' · ')),
      esc(e.charge || (e.points || 0) + '分'),
      resultCell(e.state || (e.transferred ? '已转存' : '待转存'), '')]);
  };
  const candBlocks = [];
  const addBody = (b) => {
    const bst = b.stats || {};
    const details = (b.details || []).slice().sort((a, c) =>
      ({ '已转存': 0, '转存失败': 1, '已转存（其他轮次）': 2,
         '已跳过': 3 }[a.status] ?? 4) -
      ({ '已转存': 0, '转存失败': 1, '已转存（其他轮次）': 2,
         '已跳过': 3 }[c.status] ?? 4));
    if (details.length) {
      // 按来源汇总一行，候选全量收进可展开块：转存带画质/体积/
      // 分享者/标题，跳过带原因（本体没给写未注明，不编）
      const bySrc = new Map();
      for (const d of details) {
        const k = d.source || '未知来源';
        if (!bySrc.has(k)) bySrc.set(k, []);
        bySrc.get(k).push(d);
      }
      for (const [src, list] of bySrc) {
        const done = list.filter((d) => d.status === '已转存').length;
        const failed = list.filter((d) => d.status === '转存失败').length;
        const counts = [done && '转存 ' + done, failed && '失败 ' + failed].filter(Boolean);
        const receipt = receiptSummary(list);
        if (!sources.has(src)) {
          rows.push([esc(src), esc(['候选 ' + list.length, ...counts].join(' · ')),
            esc(receipt || '—'), resultCell(done ? '已转存' : failed ? '转存失败' : '已跳过', '')]);
        }
        const candKey = [histKey, src, b.id || b.at || ''].join('|');
        const caption = [src + ' 候选 ' + list.length + ' 条',
          ...(sources.has(src) ? [...counts, receipt] : []),
          list.length > 5 ? '分页查看' : '点开全看'].filter(Boolean).join(' · ');
        candBlocks.push('<details class="cd-cands" data-cand-key="' +
          esc(candKey) + '"' + (histCandExpanded.has(candKey) ? ' open' : '') +
          '><summary>' +
          esc(caption) +
          '</summary>' + histTable(
            ['状态', '候选', '规格', '积分', '原因'],
            list.map((d) => [
              resultCell(d.status, ''),
              esc(d.episode || '—') +
                (d.title ? '<small>' + esc(d.title) + '</small>' : ''),
              esc([d.quality, d.size,
                d.sharer ? '分享者 ' + d.sharer : '']
                .filter(Boolean).join(' · ') || '—'),
              esc([d.listed_points != null ? '标价 ' + d.listed_points + ' 分' : '',
                d.actual_points != null ? '实扣 ' + d.actual_points + ' 分' : d.owned ? '已解锁' : '']
                .filter(Boolean).join(' · ') || '积分未知'),
              esc(d.reason || d.remark ||
                (d.status === '已跳过' ? '未注明' : '—'))])) +
          '</details>');
      }
    } else {
      rows.push([esc('候选'),
        esc([(b.trigger_type === 'scheduled' ? '定时' : '手动'),
          '候选' + (bst.candidates || 0),
          bst.transferred ? '转存' + bst.transferred : '']
          .filter(Boolean).join(' · ')),
        esc(bst.points_spent ? bst.points_spent + ' 分' : '—'),
        resultCell(STATUS[b.status] || b.status || '—', '')]);
      if (b.message) notes.push(b.message);
    }
  };
  if (it.kind === 'ledger') addLedger(it.ledger || {});
  else if (it.kind === 'body') addBody(it);
  else {
    const onlyTitle = onlyTitleOf(it);
    const chaseRows = (st.rows || []).filter((r) =>
      !onlyTitle || r.title === onlyTitle);
    const multi = new Set(chaseRows.map((r) => r.title)).size > 1;
    for (const r of chaseRows) {
      if (r.receipt) receipts.push(r.source + ' · ' + r.receipt);
      sources.add(r.source);
      const done = /^(转存|洗版)\s+/.test(r.result);
      const detail = [esc(r.source),
        esc([multi ? r.title : '', r.target, r.episode, r.operation !== '查询' && '候选 ' + r.candidates,
          r.latest && r.latest !== '集数未知' && r.latest !== r.episode && !r.result.endsWith(r.latest) && '最新 ' + r.latest,
          r.have && r.have !== '暂无' && '已有 ' + r.have, r.sharer && '分享者 ' + r.sharer].filter(Boolean).join(' · ')),
        esc(done && r.points_known && r.points != null ? (r.actual ? '实扣 ' : '预计 ') + r.points + ' 分' : ''),
        resultCell(r.operation && r.result === '失败' ? r.operation + '失败' :
          r.offline ? r.result.replace(/^转存/, '已提交离线') : r.result, r.reason)];
      rows.push(detail);
      if (done && r.source === '栖影') {
        byTransfer.set(transferKey(r.target, r.result.split(/\s+/)[1]), detail);
      }
    }
    notes.push(...(st.notes || []).filter((n) => n !== st.summary &&
      (!onlyTitle || n.includes('《' + onlyTitle + '》') ||
       !/《.+?》/.test(n))));
    for (const b of it.mergedBody || []) addBody(b);
    for (const e of it.mergedLedger || []) addLedger(e);
  }
  const priority = (r) => r[3].includes('cd-res ok') ? 0 : r[3].includes('cd-res bad') ? 1 : 2;
  rows.sort((a, b) => priority(a) - priority(b));
  let html = histTable(['来源', '内容', '积分', '结果'], rows) +
    candBlocks.join('');
  const uniqNotes = [...new Set(notes.filter(Boolean))];
  if (receipts.length || uniqNotes.join(' · ').length > 70) {
    html += '<details class="cd-cands"><summary>回执与备注</summary><p class="cd-notes">' +
      [...receipts, ...uniqNotes].map(esc).join('<br>') + '</p></details>';
    uniqNotes.length = 0;
  }
  if (uniqNotes.length) {
    html += '<div class="cd-notes">' + esc(uniqNotes.join(' · ')) + '</div>';
  }
  if (!html) html = '<div class="cd-notes">' + esc(histSummary(it)) + '</div>';
  return html;
}
function resourceLedgerHtml(h) {
  // 仅切换本次 history 已返回的公开字段，不重新查源或触发转存。
  const rows = (h.resource_ledger || []).filter((row) => !histSub ||
    (row.subscription_id != null ? String(row.subscription_id) === String(histSub.id)
      : row.title === histSub.title && (typeof data === 'undefined' ||
        (data?.subs || []).filter(s => s.title === row.title).length <= 1)));
  const sources = ['全部', 'Re0', '栖影', '聚影', '盘搜'];
  const atNum = (row) => typeof row.at === 'number'
    ? (row.at < 1e12 ? row.at : row.at / 1000)
    : (Date.parse(row.at) / 1000 || 0);
  const selected = rows.filter((row) => ledgerSource === '全部' || row.source === ledgerSource)
    .sort((a, b) => atNum(b) - atNum(a));
  let html = '<div class="cd-ledger-nav" role="group" aria-label="资源来源">' +
    sources.map((name) => {
      const count = name === '全部' ? rows.length : rows.filter((r) => r.source === name).length;
      return '<button type="button" data-ledger-source="' + name +
        '" aria-pressed="' + (ledgerSource === name) + '">' + name +
        '<small>' + count + '</small></button>';
    }).join('') + '</div>';
  let checkCount = 0;
  for (const check of h.transfer_checks || []) {
    if ((histSub && String(histSub.id) !== String(check.sid)) ||
        (ledgerSource !== '全部' && check.source !== ledgerSource)) continue;
    checkCount++;
    html += '<article class="cd-entry cd-verify"><div class="cd-credit"><b>' +
      esc(check.title || '订阅 #' + check.sid) + ' · ' + esc(check.episode) +
      '</b><span class="warn">转存待核对</span></div><div>' +
      esc([check.source, DISKS[check.target] || check.target, fmtTime(check.at)].join(' · ')) +
      '</div><div class="cd-entry-hint">未收到明确结果，已暂停同集转存。请先核对本体任务和网盘。</div>' +
      '<button type="button" class="cd-chip" data-release-check="' + esc(check.id) +
      '">确认未转存，允许重试</button></article>';
  }
  if (h.body_history_unavailable && ['全部', 'Re0'].includes(ledgerSource)) {
    html += '<p class="cd-ledger-note">本体历史暂时读取不完整，Re0 记录可能缺失。</p>';
  }
  if (!selected.length) {
    if (checkCount) return html;
    return html + '<div class="cd-empty">暂无' +
      (ledgerSource === '全部' ? '资源' : esc(ledgerSource)) + '记录</div>';
  }
  html += '<div class="cd-entries">' + selected.slice(0, ledgerLimit).map((row) => {
    const good = ['已转存', '已提交离线'].includes(row.status);
    const tone = good ? 'good' : /失败|限流|冷静|待核对|失效/.test(row.status) ? 'warn' : '';
    const m = row.meta || {};
    const specs = [row.episode, row.quality || m.resolution, m.size].filter(Boolean);
    const route = [m.purpose, row.method, DISKS[row.target] || row.target].filter(Boolean);
    const price = [row.listed_points != null ? '标价 ' + row.listed_points + ' 分' : '',
      row.points].filter(Boolean).join(' · ');
    const person = row.sharer ? (row.source === '盘搜' ? '来源频道 ' : '分享者 ') + row.sharer : '';
    const fields = [
      ['资源名', m.name !== row.title ? m.name : ''], ['版本', m.edition],
      ['视频', [m.video, m.hdr, m.fps].filter(Boolean).join(' · ')],
      ['音频', m.audio], ['规格标签', m.tags && m.tags !== row.quality ? m.tags : ''], ['字幕', [m.subtitle, m.subtitle_type].filter(Boolean).join(' · ')],
      ['发布组', m.group], ['发布时间', fmtTime(m.published)],
      ['文件数', m.files], ['来源校验', m.validation], ['解锁人数', m.unlocks], ['转存尝试', m.attempts > 1 ? m.attempts + ' 次' : ''],
      ['TMDB', m.tmdb_id]
    ].filter(([,v]) => v != null && v !== '');
    const key = JSON.stringify([row.source, row.subscription_id, row.at, row.episode,
      row.target, row.status, row.sharer, m.name]);
    const open = ledgerExpanded.has(key);
    const details = fields.length ? '<details class="cd-resource" data-resource-key="' + esc(key) +
      '"' + (open ? ' open' : '') + '><summary>资源详情</summary><dl>' +
      fields.map(([k,v]) => '<dt>' + k + '</dt><dd>' + esc(v) + '</dd>').join('') +
      '</dl></details>' : '';
    const hint = [row.reason !== row.status && row.reason,
      row.retry_at && ('建议重试 ' + fmtTime(row.retry_at))].filter(Boolean).join(' · ');
    return '<article class="cd-entry"><header><span data-origin="' + esc(row.source) + '">' + esc(row.source) +
      '</span><time>' + esc(fmtTime(row.at) || '时间未知') + '</time></header>' +
      '<div class="cd-entry-title"><strong>' + esc(row.title) + '</strong>' +
      '<span class="' + tone + '">' + esc(row.status) + '</span></div>' +
      (specs.length ? '<div class="cd-specs">' + specs.map((t) => '<span>' + esc(t) + '</span>').join('') + '</div>' : '') +
      (route.length ? '<div>' + esc(route.join(' · ')) + '</div>' : '') +
      (person || price ? '<div class="cd-credit">' +
        (person ? '<span>' + esc(person) + '</span>' : '') +
        (price ? '<b>' + esc(price) + '</b>' : '') + '</div>' : '') +
      (hint ? '<div class="cd-entry-hint">' + esc(hint) + '</div>' : '') + details + '</article>';
  }).join('') + '</div>';
  if (selected.length > ledgerLimit) {
    html += '<button type="button" class="cd-chip cd-ledger-more" data-ledger-more>再看 ' +
      Math.min(20, selected.length - ledgerLimit) + ' 条</button>';
  }
  return html + '<p class="cd-ledger-note">每个来源最多显示最近 40 条。实际扣分以平台回执为准。</p>';
}

// 只汇总本剧、本轮的结果。来源行和回执可能描述同一次转存，不相加。
function historyOutcome(it) {
  const st = it.stats || {}, title = onlyTitleOf(it);
  const rows = (st.rows || []).filter((r) => !title || r.title === title);
  const bodies = it.kind === 'body' ? [it] : it.mergedBody || [];
  const entries = (it.kind === 'ledger' ? [it] : it.mergedLedger || []).map((e) => e.ledger || e);
  const details = bodies.flatMap((b) => b.details || []);
  const saved = details.filter((d) => d.status === '已转存');
  const transfers = rows.filter((r) => /^(转存\s|洗版\s|本体已转)/.test(r.result));
  const ledgerDone = entries.filter((e) => e.transferred);
  const done = !!(transfers.length || saved.length || ledgerDone.length ||
    bodies.some((b) => !b.details?.length && b.stats?.transferred));
  const single = (st.titles || []).length <= 1;
  const interrupted = it.status === 'failed' && /已中断|超过5分钟/.test(it.message || '');
  const timeout = (st.timeout_titles || []).includes(title);
  const failed = rows.filter((r) => r.result === '失败');
  const verify = rows.some((r) => r.result === '待核对');
  const pending = verify || rows.some((r) => r.result === '本体处理中') ||
    entries.some((e) => !e.transferred && !['分享已失效', '已替代'].includes(e.state));
  const running = it.status === 'running';
  const error = !!(failed.length || details.some((d) => d.status === '转存失败') ||
    bodies.some((b) => ['failed', 'partial'].includes(b.status)) ||
    (st.notes || []).some((n) => n.includes('失败') && (single || n.includes('《' + title + '》'))) ||
    (single && ['failed', 'partial'].includes(it.status)));
  const attention = !!(timeout || interrupted || pending || error);
  const unique = (a) => [...new Set(a.filter(Boolean))];
  const brief = (a) => a.slice(0, 2).join('、') + (a.length > 2 ? ' 等' + a.length + ' 项' : '');
  const parts = [];
  let label, episode = '', hint = '';
  const issue = interrupted ? '检查中断' : timeout ? '部分来源超时' :
    error ? '部分失败' : verify ? '转存待核对' : pending ? '等待确认' : '';
  if (done) {
    const all = (pred) => transfers.length && transfers.every(pred);
    label = all((r) => r.offline) ? '已提交离线' : all((r) => /^洗版/.test(r.result)) ? '已洗版' :
      all((r) => r.gap_fill) ? '已补集' : '已转存';
    const eps = unique(transfers.map((r) => r.result.split(/\s+/)[1]));
    const actual = unique(saved.map((d) => d.episode));
    const ledgerEps = ledgerDone.map((e) => e.episode_text || (e.episode > 0 ? 'E' + e.episode : ''));
    // 老记录只写最高集时，优先展示同轮明细里的实际转存范围。
    const actualRange = actual.length && transfers.length <= 1 && !ledgerDone.length &&
      (!eps.length || actual.some((ep) => !eps[0].includes(ep)));
    episode = brief(actualRange ? actual : unique([...eps,
      ...actual.filter((ep) => !eps.some((range) => range.includes(ep))),
      ...(eps.length ? [] : ledgerEps)]));
    const sources = unique([...transfers.map((r) => saved.length && r.source === '本体' ? '' : r.source), ...saved.map((d) => d.source),
      ledgerDone.length && '栖影']);
    const disks = unique([...transfers.map((r) => DISKS[r.target] || r.target),
      ...ledgerDone.map((e) => DISKS[e.target] || e.target)]);
    const one = transfers.length === 1 ? transfers[0] : null;
    const charge = sources.length === 1 && sources[0] === '栖影' && ledgerDone.length === 1 &&
      transfers.length <= 1 ? ledgerDone[0].charge : '';
    // 本体状态可能由多个来源复述，不能按来源行数推断实际笔数。
    const specific = transfers.filter((r) => r.result !== '本体已转');
    const count = specific.length || saved.length || ledgerDone.length;
    parts.push(sources.join('、'), disks.join('、'), count > 1
      ? count + ' 笔' : charge ||
      (saved.length && !ledgerDone.length && !one?.actual ? receiptSummary(saved) :
        one?.points_known ? (one.actual ? '实扣 ' : '预计 ') + one.points + ' 分' : ''));
  } else if (running) {
    label = '检查中';
    parts.push(histSummary(it).replace(/^检查中，/, ''));
  } else if (attention) {
    label = issue === '部分失败' ? '检查失败' : issue;
    const failure = failed[0] || details.find((d) => d.status === '转存失败');
    if (failure?.operation) label = failure.operation + '失败';
    if (failure?.episode) episode = failure.episode;
    parts.push(failure?.source, failure?.target, failure?.reason || (interrupted ? '请重新检查' :
      timeout ? '本轮未查全' : verify ? '请查看资源账本' : pending ? entries[0]?.state || '等待转存结果' : '展开查看详情'));
  } else if (rows.length || bodies.length || !it.changed) {
    const sources = unique(rows.map((r) => r.source));
    const count = rows.length ? rows.reduce((n, r) => n + (r.candidates || 0), 0) :
      details.length || st.candidates || 0;
    const skipped = rows.find((r) => r.result === '跳过' && r.reason);
    label = skipped ? '已跳过' : '暂无新集';
    if (!skipped && (rows.length || details.length || st.candidates != null)) {
      hint = count ? count + ' 条候选' : '无候选';
    }
    parts.push(skipped?.reason, sources.length > 1 ? sources.length + ' 个来源' : sources[0],
      (rows.length || details.length || st.candidates != null) && '候选 ' + count + ' 条');
  } else {
    label = '检查结果';
    parts.push(histSummary(it));
  }
  const quiet = label === '暂无新集';
  const tone = attention ? 'warn' : done ? 'success' : running ? 'running' : 'quiet';
  return { label, episode, hint, issue: done ? issue : '', meta: parts.filter(Boolean).join(' · '), tone,
    done, attention, quiet, interrupted: interrupted && !done };
}

// 按本地日历划分时间线。无有效时间的旧记录不猜日期。
function historyStamp(at, year) {
  const stamp = histAt({ at });
  const d = new Date(stamp * 1000);
  if (!stamp || !Number.isFinite(+d)) return { day: '日期未知', clock: '—' };
  const two = (n) => String(n).padStart(2, '0');
  return {
    day: (d.getFullYear() === year ? '' : d.getFullYear() + '年') +
      (d.getMonth() + 1) + '月' + d.getDate() + '日',
    clock: two(d.getHours()) + ':' + two(d.getMinutes())
  };
}

function renderHistory(h) {
  updateSummary();
  const details = new Map();
  const year = new Date().getFullYear();
  let bindCards;
  let items = h.items || [];
  if (!items.length && (h.runs || h.body || h.ledger)) {
    items = [].concat(
      (h.runs || []).map((r) => ({ kind: 'chase', category: '追更检查',
        at: r.at, title: '追更检查', message: r.message,
        changed: !isNoNewRun(r) })),
      (h.body || []).map((b) => ({ kind: 'body', category: '本体检查',
        at: b.started_at, title: b.title || '到期检查', status: b.status,
        subscription_id: b.subscription_id,
        message: b.message, details: b.details,
        changed: !isNoNewBody(b) })),
      (h.ledger || []).map((e) => ({ kind: 'ledger', category: '栖影解锁',
        at: e.at, title: '订阅', ledger: e, changed: true })))
      .sort((a, b) => histAt(b) - histAt(a));
  }
  const filters = [['all', '全部'], ['attention', '需关注'], ['done', '有进展'],
    ['quiet', '无新集'], ['ledger', '资源账本']];
  const isHeartbeatOnly = (it) => {
    if (it.kind !== 'chase' || it.changed) return false;
    const st = it.stats || {};
    if ((st.rows || []).length) return false;
    const txt = (st.notes || []).join(' ') || String(it.message || '');
    return /未到期|未到检查间隔|已完结已停止/.test(txt) &&
      !/候选\d+条|转存|失败|手动/.test(txt);
  };
  const matched = items.filter((it) => !isHeartbeatOnly(it))
    .filter(histMatchesSub);
  const expanded = histFilter === 'ledger' ? [] : expandHistByTitle(
    matched.every(it => it.series) ? matched : mergeHistRounds(matched));
  const views = new Map(expanded.map((it) => [it, historyOutcome(it)]));
  const accepts = (it) => histFilter === 'all' || views.get(it)[histFilter];
  const shown = expanded.filter(accepts);
  let html = '<div class="cd-sec cd-hist-heading">' +
    (histSub ? '<span class="cd-hist-sub">《' + esc(histSub.title) + '》' +
      '<button type="button" data-hist-clear aria-label="清除剧集筛选，' +
      '看全部记录">✕ 全部</button></span>' : '') + '</div>' +
    '<div class="cd-hist-filters">' + filters.map((f) =>
      '<button type="button" class="cd-chip' +
      (histFilter === f[0] ? ' on' : '') + '" data-hist-filter="' + f[0] +
      '" aria-pressed="' + (histFilter === f[0]) + '">' + f[1] + '</button>').join('') + '</div>';
  if (histFilter === 'ledger') {
    html += h.resource_ledger ? resourceLedgerHtml(h) :
      '<div class="cd-empty" id="cd-ledger-loading">正在读取资源账本…</div>';
  } else if (!shown.length) {
    html += '<div class="cd-empty">' + (histSub
      ? '《' + esc(histSub.title) + '》还没有符合的追更记录，点上方「✕ 全部」看全部。'
      : histFilter === 'done' ? '暂无转存记录。'
      : histFilter === 'attention' ? '暂无需要关注的记录。'
      : histFilter === 'quiet' ? '还没有未发现新集的检查记录。'
      : '还没有追更记录，定时心跳或手动运行后会出现在这里。') + '</div>';
  } else {
    const titles = {}, types = {};
    ((data && data.subs) || []).forEach((x) => { titles[x.id] = x.title; types[x.id] = x.media_type; });
    if (h.body_history_unavailable) html += '<p class="cd-notes">部分候选明细暂不可用</p>';
    const marks = { success: 'M5 10l3 3 7-7', warn: 'M10 5v6m0 3v.2',
      running: 'M10 5v5l3 2' };
    const logHtml = (view, stamp, buildDetail, histKey) => {
      details.set(histKey, buildDetail);
      const open = histExpanded.has(histKey);
      const mark = marks[view.tone];
      const status = view.issue ? '<span class="cd-round-issue">' + esc(view.issue) + '</span>' : '';
      return '<div class="cd-log' + (open ? ' open' : '') + '" data-expand data-hist-key="' +
        esc(histKey) + '"><button type="button" class="cd-round-toggle is-' + view.tone +
        '" aria-expanded="' + open + '"><time aria-label="' + esc(stamp.day + ' ' + stamp.clock) + '">' +
        esc(stamp.clock) + '</time><span class="cd-node" aria-hidden="true">' +
        (mark ? '<svg viewBox="0 0 20 20"><path d="' + mark + '"/></svg>' : '') +
        '</span><span class="cd-round-result"><span>' + esc(view.label) + '</span>' +
        (view.episode ? '<b>' + esc(view.episode) + '</b>' : '') + status +
        (view.hint ? '<small>' + esc(view.hint) + '</small>' : '') +
        '</span><span class="cd-chev" aria-hidden="true"></span>' +
        (view.meta ? '<span class="cd-log-one">' + esc(view.meta) + '</span>' : '') +
        '</button><div class="cd-log-detail"' + (open ? '' : ' hidden') + '>' +
        (open ? buildDetail() : '') + '</div></div>';
    };
    const itemHtml = (it, stamp) => {
      const histKey = [it.kind || '', it.series || '', it.id || it.at || '',
        it._onlyTitle || it.subscription_id || it.ledger?.subscription_id || ''].join('|');
      const view = views.get(it);
      const sid = it.subscription_id || it.ledger?.subscription_id;
      if (!it._onlyTitle && sid) view.meta = ['订阅 #' + sid, view.meta].filter(Boolean).join(' · ');
      return logHtml(view, stamp, () => histDetail(it, titles, types, histKey), histKey);
    };
    const dup = new Set(), names = new Set();
    for (const it of expanded) {
      if (names.has(it._onlyTitle)) dup.add(it._onlyTitle);
      names.add(it._onlyTitle);
    }
    html += '<div class="cd-hist-group cd-recent-note">每部订阅显示最近一次结果 · 点开看历次检查</div>';
    const cards = shown.slice(0, histLimit);
    html += cards.map((it, i) => {
      const v = views.get(it), stamp = historyStamp(it.at, year);
      const title = it._onlyTitle || '全局检查';
      const suffix = it.subscription_id != null ? (dup.has(title) ? ' #' + it.subscription_id : '') :
        (it._onlyTitle ? ' · 未关联' : '');
      const text = (v.meta || v.hint || '').replace(/ · 请查看本体任务记录$/, '');
      const meta = [v.episode, v.issue, text].filter(Boolean).join(' · ');
      return '<details class="cd-series" data-series-index="' + i + '"' +
        (openSeries.has(it.series) ? ' open' : '') + '><summary>' +
        '<span class="cd-series-heading"><b>' + esc(title + suffix) + '</b>' +
        '<strong class="is-' + v.tone + '">' + esc(v.label) + '</strong></span>' +
        '<span class="cd-series-sub"><span>' + esc(meta || '查看本轮详情') + '</span>' +
        '<time>' + esc(stamp.day + ' ' + stamp.clock) + '<i class="cd-chev"></i></time></span>' +
        '</summary><div class="cd-series-inside"></div></details>';
    }).join('');
    if (shown.length > histLimit) html += '<button type="button" class="cd-chip cd-ledger-more" data-history-more>继续查看 · 还有 ' +
      (shown.length - histLimit) + ' 部</button>';
    bindCards = () => root.querySelectorAll('[data-series-index]').forEach((card) => {
      const item = cards[Number(card.dataset.seriesIndex)];
      const area = card.querySelector('.cd-series-inside');
      let started = false;
      async function appendPage(view, cursor, button) {
        if (button.disabled) return;
        button.disabled = true;
        button.textContent = '读取中…';
        try {
          const page = await call('history', {view, cursor, series:item.series, sid:item.subscription_id});
          if (!card.isConnected) return;
          const list = (page.items || []).map(it => ({...it, _onlyTitle:it.title || ''}));
          const box = document.createElement('div');
          box.className = 'cd-logs';
          if (view === 'candidates') {
            box.innerHTML = list.map(it => '<details class="cd-older-body"><summary>' +
              esc(fmtTime(it.at)) + ' · 候选明细' + esc(it.range || '') + '</summary>' +
              histDetail(it, titles, types, 'candidates|' + item.series + '|' + it.cursor) + '</details>').join('') ||
              '<p class="cd-notes">' + (page.body_history_unavailable ? '候选明细暂时无法读取' : '近期没有可核对的候选明细') + '</p>';
          } else {
            if (!cursor && list.length) {
              const latest = list.shift();
              if (String(latest.id) !== String(item.id) || latest.status !== item.status) {
                area.textContent = '这部订阅有新结果，请刷新追更记录。';
                return;
              }
              box.innerHTML = '<div class="cd-latest-detail cd-log-detail">' +
                histDetail(latest, titles, types, item.series + '|' + latest.id) + '</div>';
            }
            for (const it of list) views.set(it, historyOutcome(it));
            const groups = groupConsecutive(list, it => {
              const v = views.get(it);
              return v.quiet ? 'quiet' : v.interrupted ? 'interrupted' : '';
            });
            let day = '';
            const title = item.series;
            box.insertAdjacentHTML('beforeend', groups.map(g => {
              const first = g.items[0], stamp = historyStamp(first.at, year);
              const heading = day === stamp.day ? '' : '<div class="cd-log-day">' + esc(stamp.day) + '</div>';
              day = stamp.day;
              if (g.items.length === 1) return heading + itemHtml(first, stamp);
              const earliest = g.items[g.items.length - 1];
              return heading + logHtml({...views.get(first), hint:'连续 ' + g.items.length + ' 次'}, stamp,
                () => histTable(['时间', '概览'], g.items.map(it => [
                  esc(fmtTime(it.at)), esc(views.get(it).meta || histSummary(it))])),
                'group|' + title + '|' + (earliest.at || ''));
            }).join(''));
            if (!box.hasChildNodes()) box.textContent = '暂无更多记录，请刷新后查看。';
          }
          button.before(box);
          bindRows(box);
          if (page.next) {
            button.disabled = false;
            button.textContent = '更早记录';
            button.onclick = () => appendPage(view, page.next, button);
          } else button.remove();
        } catch (e) {
          button.disabled = false;
          button.textContent = '未读到详情，点击重试';
          button.onclick = () => appendPage(view, cursor, button);
        }
      }
      function toggle() {
        if (!card.open) { openSeries.delete(item.series); return; }
        openSeries.add(item.series);
        if (started) return;
        started = true;
        area.innerHTML = '<button type="button" class="cd-chip">读取历次检查</button>';
        appendPage('series', '', area.firstElementChild);
        if (item.subscription_id != null) {
          const b = document.createElement('button');
          b.type = 'button'; b.className = 'cd-chip'; b.textContent = '查看近期候选明细';
          b.onclick = () => appendPage('candidates', '', b);
          area.appendChild(b);
        }
      }
      card.addEventListener('toggle', toggle);
      if (card.open) toggle();
    });
  }
  $('#cd-main').innerHTML = html;
  if (bindCards) bindCards();
  if (histFilter === 'ledger' && !h.resource_ledger) {
    const slot = $('#cd-ledger-loading');
    readHistoryPages('ledger').then(page => {
      if (slot.isConnected && histFilter === 'ledger') {
        Object.assign(h, page);
        renderHistory(h);
      }
    }).catch(() => { if (slot.isConnected) slot.textContent = '账本读取失败，请点击刷新重试。'; });
  }
  root.querySelectorAll('[data-release-check]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.releaseCheck;
      const check = (h.transfer_checks || []).find((v) => v.id === id);
      if (!check) return;
      modal('允许下次检查重试', '<p>《' + esc(check.title) + '》' + esc(check.episode) +
        ' · ' + esc(DISKS[check.target] || check.target) +
        '</p><p>仅在确认任务已失败且网盘没有收到资源时继续。仍在处理或已成功时，请取消，避免重复转存或扣分。</p>',
        '<button type="button" class="cd-btn" id="retry-no">取消</button>' +
        '<button type="button" class="cd-btn danger" id="retry-yes">确认未转存</button>');
      $('#retry-no').addEventListener('click', closeModal);
      $('#retry-yes').addEventListener('click', async (ev) => {
        const ok = ev.currentTarget;
        if (ok.disabled) return;
        ok.disabled = true;
        activeOps++;
        try {
          const result = await call('release_transfer_check', {id, confirmed_failed: true});
          mutationSeq++;
          closeModal();
          h.transfer_checks = h.transfer_checks.filter((v) => v.id !== id);
          if (tab === 'history' && historyData === h) renderHistory(h);
          TTD.notify(result.message, 'success');
        } catch (e) {
          ok.disabled = false;
          TTD.notify(e.message || '请刷新账本后核对', 'error');
        } finally { activeOps--; }
      });
    });
  });
  root.querySelectorAll('[data-resource-key]').forEach((el) => {
    el.addEventListener('toggle', () => {
      if (el.open) ledgerExpanded.add(el.dataset.resourceKey);
      else ledgerExpanded.delete(el.dataset.resourceKey);
    });
  });
  root.querySelectorAll('[data-ledger-source]').forEach((btn) => {
    btn.addEventListener('click', () => {
      ledgerSource = btn.dataset.ledgerSource;
      ledgerLimit = 20;
      renderHistory(h);
    });
  });
  root.querySelector('[data-history-more]')?.addEventListener('click', () => {
    histLimit += 100;
    renderHistory(h);
  });
  const more = root.querySelector('[data-ledger-more]');
  if (more) more.addEventListener('click', () => {
    ledgerLimit += 20;
    renderHistory(h);
  });
  const clearBtn = root.querySelector('[data-hist-clear]');
  if (clearBtn) clearBtn.addEventListener('click', () => {
    histSub = null;
    if (historyData) renderHistory(historyData);
  });
  root.querySelectorAll('[data-hist-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      histFilter = btn.dataset.histFilter;
      histLimit = 100;
      ledgerSource = '全部';
      ledgerLimit = 20;
      if (historyData) renderHistory(historyData);
    });
  });
  function bindDetails(container) {
    container.querySelectorAll('.cd-cands').forEach((el) => {
      el.addEventListener('click', (e) => e.stopPropagation());
      el.addEventListener('toggle', () => {
        if (el.open && el.dataset.candKey) histCandExpanded.add(el.dataset.candKey);
        else if (el.dataset.candKey) histCandExpanded.delete(el.dataset.candKey);
      });
    });
    container.querySelectorAll('.cd-pager').forEach((nav) => {
      const rows = nav.previousElementSibling.querySelectorAll('tbody tr');
      const buttons = nav.querySelectorAll('button');
      const pages = Math.ceil(rows.length / 5);
      let page = 0;
      buttons.forEach((button, i) => button.addEventListener('click', () => {
        page = Math.max(0, Math.min(pages - 1, page + (i ? 1 : -1)));
        rows.forEach((tr, j) => { tr.hidden = Math.floor(j / 5) !== page; });
        buttons[0].disabled = !page;
        buttons[1].disabled = page === pages - 1;
        nav.querySelector('output').textContent = (page + 1) + ' / ' + pages;
        nav.closest('details').scrollIntoView({ block: 'start' });
      }));
    });
  }
  function bindRows(container) {
    bindDetails(container);
    container.querySelectorAll('.cd-log[data-expand]').forEach((el) => {
      const toggle = el.querySelector('.cd-round-toggle');
      toggle.addEventListener('click', () => {
        const d = el.querySelector('.cd-log-detail');
        const open = el.classList.toggle('open');
        toggle.setAttribute('aria-expanded', String(open));
        if (d && open && !d.hasChildNodes()) {
          d.innerHTML = details.get(el.dataset.histKey)?.() || '';
          bindDetails(d);
        }
        if (d) d.hidden = !open;
        if (open) histExpanded.add(el.dataset.histKey);
        else histExpanded.delete(el.dataset.histKey);
      });
    });
  }
}

// ---------- 设置 / 编辑 / 新增 / 删除 ----------
let providers = null;
let modalOpener = null;
const overlay = $('#cd-modal');
function fitModal() {
  const view = window.visualViewport;
  if (overlay.hidden || !view || view.scale !== 1) return;
  overlay.style.setProperty('--cd-top', view.offsetTop + 'px');
  overlay.style.setProperty('--cd-height', view.height + 'px');
  overlay.classList.toggle('cd-keyboard', window.innerHeight - view.height > 100);
}
function modal(title, body, foot) {
  if (overlay.hidden) {
    modalOpener = root.activeElement || document.activeElement;
    for (const sibling of overlay.parentElement.children) {
      if (sibling !== overlay) sibling.inert = true;
    }
    if (window.visualViewport) {
      window.visualViewport.addEventListener('resize', fitModal);
      window.visualViewport.addEventListener('scroll', fitModal);
    }
  }
  $('#cd-modal-title').textContent = title;
  $('#cd-modal-body').innerHTML = body;
  $('#cd-modal-foot').innerHTML = foot || '';
  overlay.hidden = false;
  fitModal();
  $('#cd-modal-body').scrollTop = 0;
  $('#cd-modal-close').focus({preventScroll: true});
}
function closeModal() {
  if (overlay.hidden) return;
  overlay.hidden = true;
  if (window.visualViewport) {
    window.visualViewport.removeEventListener('resize', fitModal);
    window.visualViewport.removeEventListener('scroll', fitModal);
  }
  for (const sibling of overlay.parentElement.children) {
    if (sibling !== overlay) sibling.inert = false;
  }
  if (modalOpener && modalOpener.isConnected) modalOpener.focus({preventScroll: true});
  modalOpener = null;
  searchSeq++; // 作废未回来的搜索结果，关弹窗后不再回填
  if (searchTimer) { clearTimeout(searchTimer); searchTimer = null; }
}
overlay.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !e.isComposing) { e.preventDefault(); closeModal(); }
});
$('#cd-modal-close').addEventListener('click', closeModal);
$('#cd-modal').addEventListener('click', (e) => {
  if (e.target === $('#cd-modal')) closeModal();
});

function timerCard(s) {
  const hb = s.heartbeat_at ? Math.floor(Date.now() / 1000) - s.heartbeat_at : null;
  const check = [
    '①运行动作：' + (!s.action || s.action === 'fix' ? '追更检查 ✓' : '保存时自动纠正 ✓'),
    '②令牌：' + (s.token_saved ? '已保存 ✓' : '未填 ✗ 先到实用工具填令牌保存'),
    '③心跳计划：' + (s.enabled === false
      ? '总开关已关闭，心跳只确认定时在跑、不查不转'
      : hb === null ? '还没跑过，启用后每 5 分钟自动跑'
      : hb < 660 ? '正常 ✓（' + Math.max(0, Math.floor(hb / 60)) + ' 分钟前跑过）'
      : Math.floor(hb / 60) + ' 分钟没跑 ✗ 检查插件是否启用、定时计划是否暂停')];
  return '<div class="cd-timer"><b>定时追更 · 自动心跳</b>' +
    check.map((x) => '<div class="cd-check-line">' + esc(x) + '</div>').join('') +
    '<p class="cd-hint">每 5 分钟检查一次调度。每部剧按订阅间隔到期后执行，无需另建定时计划。</p>' +
    '<p class="cd-hint">令牌在实用工具中管理。这里的开关和积分上限需点「保存设置」后生效。</p></div>';
}
// ---- 表单优雅交互：toggle / 密码显隐 / stepper / 校验 ----
// 只改呈现与交互，不改字段名、id 与保存 payload。
function toggleRow(id, checked, title, hint) {
  return '<label class="cd-toggle-row"><span class="cd-toggle-text"><b>' +
    esc(title) + '</b>' +
    (hint ? '<small>' + esc(hint) + '</small>' : '') + '</span>' +
    '<span class="cd-switch"><input type="checkbox" id="' + id + '"' +
    (checked ? ' checked' : '') + '><i></i></span></label>';
}
function passwordField(id, title, placeholder, hint) {
  return '<div class="cd-field"><label class="cd-field-label" for="' + id +
    '">' + esc(title) + '</label>' +
    '<div class="cd-pw-wrap"><input type="password" id="' + id +
    '" placeholder="' + esc(placeholder) + '" autocomplete="off">' +
    // 侧栏不回显已保存令牌，空输入时显示/隐藏按钮无意义：填了新令牌才出现
    '<button type="button" class="cd-pw-eye" data-pw-toggle="' + id +
    '" aria-label="显示或隐藏' + esc(title) +
    '" aria-pressed="false" hidden>显示</button></div>' +
    (hint ? '<small class="cd-hint">' + esc(hint) + '</small>' : '') +
    '</div>';
}
function pointsField(id, title, value, hint, placeholder) {
  return '<div class="cd-field"><label class="cd-field-label" for="' + id +
    '">' + esc(title) + '</label>' +
    '<div class="cd-stepper">' +
    '<button type="button" data-step="-1" data-step-for="' + id +
    '" aria-label="减少">−</button>' +
    '<input type="number" id="' + id + '" min="0" step="1" ' +
    (placeholder ? 'placeholder="' + esc(placeholder) + '" ' : '') +
    'inputmode="numeric" pattern="[0-9]*" data-nonneg value="' + value + '">' +
    '<button type="button" data-step="1" data-step-for="' + id +
    '" aria-label="增加">＋</button></div>' +
    '<small class="cd-field-err" id="' + id +
    '-err" hidden>请输入非负整数（0 或正整数）</small>' +
    (hint ? '<small class="cd-hint">' + esc(hint) + '</small>' : '') +
    '</div>';
}
// 积分上限等非负整数：空值沿用原语义（保存时取默认），非法内联报错不提交
function validateNonNeg(input) {
  if (!input) return true;
  const v = String(input.value == null ? '' : input.value).trim();
  // 减号/不完整指数等坏输入时 value 是空串、validity.badInput
  // 为真：不能当真空值（继承）保存，必须拦下报错
  const bad = !!(input.validity && input.validity.badInput);
  const ok = !bad && (v === '' || /^\d+$/.test(v));
  const err = root.querySelector('#' + input.id + '-err');
  if (err) err.hidden = ok;
  input.classList.toggle('cd-invalid', !ok);
  input.setAttribute('aria-invalid', ok ? 'false' : 'true');
  return ok;
}
const ORDER_SOURCES = {re0: 'Re0', hdhaven: '栖影', juying: '聚影', pansou: '盘搜'};
function orderField(id, value, inherited = null) {
  return '<div class="cd-order" data-inherit="' + esc(inherited || '') + '">' +
    '<input type="hidden" id="' + id + '" value="' + esc(value || '') + '">' +
    '<div class="cd-order-head"><strong>站点优先级</strong>' +
    '<button type="button" class="cd-order-mode" aria-expanded="false"></button></div>' +
    '<div class="cd-order-list"></div><small class="cd-hint"></small></div>';
}
function bindOrder(box, local) {
  const input = box.querySelector('input'), mode = box.querySelector('.cd-order-mode');
  const list = box.querySelector('.cd-order-list'), hint = box.querySelector('small');
  const inherit = box.dataset.inherit;
  function render() {
    const custom = !!input.value;
    mode.setAttribute('aria-expanded', String(custom));
    mode.textContent = custom ? (local ? '跟随全局' : '恢复自动') : '自定义';
    const order = (input.value || inherit).split(',').filter(s => Object.prototype.hasOwnProperty.call(ORDER_SOURCES, s));
    list.hidden = !custom;
    list.innerHTML = custom ? order.map((id, i) => {
      const name = ORDER_SOURCES[id];
      const move = (step, label, disabled) => '<button type="button" aria-label="' + label + name +
        '" data-move="' + step + '" data-idx="' + i + '"' + (disabled ? ' disabled' : '') +
        '><svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">' +
        '<path d="' + (step < 0 ? 'M5 12l5-5 5 5' : 'M5 8l5 5 5-5') +
        '" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></button>';
      return '<div class="cd-order-row"><span>' + (i+1) + '</span><b>' + name + '</b>' +
        move(-1,'上移',i === 0) + move(1,'下移',i === order.length-1) + '</div>';
    }).join('') : '';
    hint.textContent = custom
      ? '同画质先用免费或已解锁资源。付费时按上面顺序选，同站选低分。已关闭或超限的站点会跳过。'
      : local ? '跟随全局 · ' + (order.length ? order.map(id=>ORDER_SOURCES[id]).join(' › ') : '自动排序')
      : '自动排序 · 先补缺再追新，同集优先画质，再选低分。';
  }
  function change(value) {
    input.value = value;
    render();
    input.dispatchEvent(new Event('input', {bubbles:true}));
  }
  mode.addEventListener('click', () => change(input.value ? '' : inherit || Object.keys(ORDER_SOURCES).join(',')));
  list.addEventListener('click', e => {
    const btn = e.target.closest('[data-move]');
    if (!btn || btn.disabled || !input.value) return;
    const order = input.value.split(','), i = Number(btn.dataset.idx), j = i + Number(btn.dataset.move);
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    change(order.join(','));
    const row = list.children[j];
    (row.querySelector('[data-move="' + btn.dataset.move + '"]:enabled') ||
      row.querySelector('button:enabled'))?.focus({preventScroll:true});
  });
  input.addEventListener('change', render);
  render();
}

function wireFormEnhancements(scope) {
  const box = scope || root;
  box.querySelectorAll('.cd-order').forEach(el => bindOrder(el, !!el.closest('#cd-edit-form')));
  box.querySelectorAll('[data-pw-toggle]').forEach((btn) => {
    const pwInput = root.querySelector('#' + btn.dataset.pwToggle);
    if (pwInput) pwInput.addEventListener('input', () => {
      btn.hidden = !pwInput.value;
      if (!pwInput.value) {
        pwInput.type = 'password';
        btn.textContent = '显示';
        btn.setAttribute('aria-pressed', 'false');
      }
    });
    btn.addEventListener('click', () => {
      const input = root.querySelector('#' + btn.dataset.pwToggle);
      if (!input) return;
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      btn.textContent = show ? '隐藏' : '显示';
      btn.setAttribute('aria-pressed', show ? 'true' : 'false');
      input.focus();
    });
  });
  box.querySelectorAll('[data-step]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const input = root.querySelector('#' + btn.dataset.stepFor);
      if (!input) return;
      if (input.validity && input.validity.badInput) {
        validateNonNeg(input); input.focus(); return;
      }
      const cur = /^\d+$/.test(String(input.value).trim())
        ? Number(input.value) : 0;
      input.value = Math.max(0, cur + Number(btn.dataset.step));
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
  });
  box.querySelectorAll('[data-nonneg]').forEach((input) => {
    input.addEventListener('input', () => validateNonNeg(input));
  });
  // 画质 segmented：点选同步隐藏 select，保存仍读 #ed-quality 的值
  box.querySelectorAll('[data-quality]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const sel = $('#ed-quality');
      if (!sel) return;
      sel.value = btn.dataset.quality;
      sel.dataset.touched = '1';
      box.querySelectorAll('[data-quality]').forEach((b) => {
        const on = b === btn;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });
}
function renderSettings() {
  const s = (data && data.settings) || settingsData || {};
  $('#cd-summary').textContent = '插件设置';
  $('#cd-main').innerHTML =
    '<form class="cd-form cd-settings" id="cd-settings-form" novalidate>' +
    '<section class="cd-group"><h3>总开关与联动</h3>' +
    toggleRow('set-enabled', s.enabled !== false, '追更总开关',
      '关掉后心跳、立即追更、立即检查都不查不转') +
    toggleRow('set-hd-enabled', !!s.hdhaven_enabled, '栖影联动',
      '开启后栖影来源参与检查') +
    toggleRow('set-ps-enabled', s.pansou_enabled !== false, '盘搜联动',
      '115 / 123 / 光鸭，免费') +
    toggleRow('set-jy-enabled', s.juying_enabled === true, '聚影联动',
      '填写个人 Key 后开启，支持 115、123、光鸭') +
    '</section><section class="cd-group"><h3>转存与完结</h3>' +
    toggleRow('set-offline-enabled', s.offline_enabled === true, '离线兜底',
      '优先转存分享链接，缺少分享时尝试磁力或 ED2K') +
    toggleRow('set-complete-stop', s.complete_auto_stop !== false,
      '完结自动停止', '集齐后停止检查，关闭后继续查找更高画质') +
    '</section><section class="cd-group cd-caps" aria-label="分来源积分上限">' +
    '<h3>来源积分上限<button type="button" id="cd-inherit" aria-label="恢复全部来源为继承">恢复继承</button></h3>' +
    pointsField('set-re0-points', 'Re0', s.re0_max_points ?? '', '', '继承') +
    pointsField('set-hd-src-points', '栖影', s.hdhaven_max_points ?? '', '', '继承') +
    pointsField('set-jy-points', '聚影', s.juying_max_points ?? '', '', '继承') +
    '<small class="cd-hint">留空继承全局/订阅原上限，设置后取较低值。<br>' +
    '填 0 只转免费/已解锁资源。盘搜始终免费。</small></section>' +
    '<section class="cd-group cd-priority">' + orderField('set-order', s.source_order) + '</section>' +
    timerCard(s) +
    // 令牌配置只在实用工具，侧栏隐藏令牌区；隐藏字段保留保存 payload
    '<input type="hidden" id="set-token" value="">' +
    '<input type="hidden" id="set-hd-points" value="' +
    (s.hdhaven_global_max_points ?? 10) + '">' +
    '<input type="hidden" id="set-hd-token" value="">' +
    '<input type="checkbox" id="set-hd-clear" hidden>' +
    '<div class="cd-save-bar" id="cd-save-bar" data-dirty="false">' +
    '<span role="status" aria-live="polite">暂无改动</span>' +
    '<span class="cd-save-actions">' +
    '<button type="button" class="cd-btn ghost" id="cd-save-revert" disabled>撤销</button>' +
    '<button type="button" id="cd-save-settings" class="cd-btn primary" disabled>保存设置</button>' +
    '</span></div>' +
    '</form>';
  const form = $('#cd-settings-form');
  wireFormEnhancements(form);
  // 手动保存区始终占位，避免编辑时页面跳动。
  const saveBar=$('#cd-save-bar');
  const snapToggles=['set-enabled','set-hd-enabled','set-ps-enabled',
    'set-jy-enabled','set-offline-enabled','set-complete-stop'];
  const snapPoints=['set-re0-points','set-hd-src-points','set-jy-points'];
  const snap=()=>JSON.stringify([snapToggles.map((id)=>$('#'+id).checked),
    snapPoints.map((id)=>{const el=$('#'+id);
      return (el.validity && el.validity.badInput ? '!' : '')
        + el.value.trim();}), $('#set-order').value]);
  const inherit = $('#cd-inherit');
  for (const id of snapPoints) {
    const input = $('#' + id);
    const stepper = input.closest('.cd-stepper');
    const value = document.createElement('span');
    value.className = 'cd-cap-value';
    value.setAttribute('aria-hidden', 'true');
    stepper.append(value);
    const source = input.labels[0].textContent;
    input.setAttribute('aria-label', source + '积分上限，留空继承');
    stepper.querySelectorAll('button').forEach(btn => {
      btn.setAttribute('aria-label', (btn.dataset.step === '1' ? '增加' : '减少') + source + '积分上限');
    });
  }
  let savedSnap=snap();
  let saving=false;
  const refreshSaveBar=()=>{
    const dirty = snap() !== savedSnap;
    for (const id of snapPoints) {
      const el = $('#' + id);
      const value = el.closest('.cd-stepper').querySelector('.cd-cap-value');
      value.textContent = el.value === '' ? '' : el.value + ' 分';
    }
    saveBar.dataset.dirty = String(dirty);
    if (!saving) {
      saveBar.querySelector('[role=status]').textContent = dirty ? '有未保存改动' : '暂无改动';
      saveBar.querySelectorAll('button').forEach(b => { b.disabled = !dirty; });
    }
  };
  form.addEventListener('change',refreshSaveBar);
  form.addEventListener('input',refreshSaveBar);
  inherit.addEventListener('click', () => {
    if (saving) return;
    for (const id of snapPoints) {
      const el = $('#' + id);
      el.value = '';
      validateNonNeg(el);
    }
    refreshSaveBar();
  });
  refreshSaveBar();
  $('#cd-save-revert').addEventListener('click',()=>{
    const vals=JSON.parse(savedSnap);
    $('#set-order').value=vals[2];
    $('#set-order').dispatchEvent(new Event('change'));
    snapToggles.forEach((id,i)=>{$('#'+id).checked=vals[0][i];});
    snapPoints.forEach((id,i)=>{$('#'+id).value=vals[1][i];
      validateNonNeg($('#'+id));});
    refreshSaveBar();
  });
  // 沙箱未开放 allow-forms 时，原生提交甚至不会触发 submit 事件。
  const saveSettings = async (e) => {
    e.preventDefault();
    if (saving) return;
    if (snap() === savedSnap) return;
    if (!validateNonNeg($('#set-hd-points'))) {
      $('#set-hd-points').focus();
      return;
    }
    for (const pid of ['set-re0-points', 'set-hd-src-points',
                       'set-jy-points']) {
      if (!validateNonNeg($('#' + pid))) {
        $('#' + pid).focus();
        return;
      }
    }
    const srcCap=(id)=>{const v=$('#'+id).value.trim();
      return v === '' ? '' : Number(v);};
    if ($('#set-enabled').checked && !$('#set-token').value.trim() &&
        !((data && data.settings && data.settings.token_saved) ||
          (settingsData && settingsData.token_saved))) {
      TTD.notify('OpenAPI 令牌必填，请先到实用工具填写', 'error');
      return;
    }
    // 提交时记录快照并禁用字段：等待期间改回旧值不会让页面与
    // 服务端不一致还藏保存条；成功后只确认这次提交的值
    const submittedSnap=snap();
    const payload={
      token: $('#set-token').value,
      enabled: $('#set-enabled').checked,
      hdhaven_enabled: $('#set-hd-enabled').checked,
      pansou_enabled: $('#set-ps-enabled').checked,
      juying_enabled: $('#set-jy-enabled').checked,
      offline_enabled: $('#set-offline-enabled').checked,
      complete_auto_stop: $('#set-complete-stop').checked,
      // 全局上限只由工具箱维护，侧栏不回写隐藏字段的旧值。
      source_order: $('#set-order').value,
      re0_max_points: srcCap('set-re0-points'),
      hdhaven_max_points: srcCap('set-hd-src-points'),
      juying_max_points: srcCap('set-jy-points'),
      hdhaven_token: $('#set-hd-token').value.trim(),
      clear_hdhaven_token: $('#set-hd-clear').checked };
    saving=true;
    const saveLabel = saveBar.querySelector('[role=status]');
    saveLabel.textContent = '正在保存并核对…';
    const lockEls=[...snapToggles,...snapPoints].map((id)=>$('#'+id))
      .concat(Array.from(form.querySelectorAll(
        '#cd-save-bar button, #cd-inherit, [data-step], .cd-order button:enabled')));
    lockEls.forEach((el)=>{ if (el) el.disabled=true; });
    try {
      const saved = await call('save_settings', payload);
      const r = await call('get_settings');
      const keys = ['enabled','hdhaven_enabled','pansou_enabled',
        'juying_enabled','offline_enabled','complete_auto_stop',
        're0_max_points','hdhaven_max_points','juying_max_points'];
      if (!r?.settings || !saved?.settings ||
          (r.settings.source_order || '') !== payload.source_order || keys.some((key) =>
        (payload[key] === '' ? null : payload[key]) !== (r.settings[key] ?? null))) {
        throw new Error('设置回读与提交内容不同，请刷新后核对');
      }
      if (data) data.settings = r.settings;
      settingsData = r.settings;
      banner(r.settings);
      mutationSeq++;
      if (!form.isConnected) { TTD.notify('已保存', 'success'); return; }
      $('#set-token').value = '';
      $('#set-token').placeholder = '已保存，填新令牌可更换';
      $('#set-hd-token').value = '';
      if (r.settings.hdhaven_token_saved) {
        $('#set-hd-token').placeholder = '已保存，留空不改';
      }
      $('#set-hd-clear').checked = false;
      if (snap()===submittedSnap) {
        // 以服务端返回为准同步（继承空值/归一化），再确认快照
        const sv=r.settings;
        const togMap={'set-enabled':sv.enabled!==false,
          'set-hd-enabled':!!sv.hdhaven_enabled,
          'set-ps-enabled':sv.pansou_enabled!==false,
          'set-jy-enabled':sv.juying_enabled===true,
          'set-offline-enabled':sv.offline_enabled===true,
          'set-complete-stop':sv.complete_auto_stop!==false};
        snapToggles.forEach((id)=>{$('#'+id).checked=togMap[id];});
        const ptMap={'set-re0-points':sv.re0_max_points,
          'set-hd-src-points':sv.hdhaven_max_points,
          'set-jy-points':sv.juying_max_points};
        snapPoints.forEach((id)=>{
          $('#'+id).value=(ptMap[id]==null?'':ptMap[id]);
          validateNonNeg($('#'+id));});
        savedSnap=snap();
      } else {
        // 表单已变化：只确认本次提交，保留待保存提示
        savedSnap=submittedSnap;
      }
      refreshSaveBar();
      saveLabel.textContent = snap() === savedSnap ? '已保存' : '有未保存改动';
      TTD.notify('已保存', 'success');
    } catch (err) {
      saveLabel.textContent = err.message || '保存失败，请重试';
      TTD.notify(saveLabel.textContent, 'error');
      if (form.isConnected) refreshSaveBar();
    } finally {
      saving=false;
      lockEls.forEach((el)=>{ if (el) el.disabled=false; });
      saveBar.querySelectorAll('button').forEach(b => { b.disabled = saveBar.dataset.dirty !== 'true'; });
    }
  };
  bindFormAction(form, $('#cd-save-settings'), saveSettings);
}

function bindFormAction(form, button, action) {
  button.addEventListener('click', action);
  form.addEventListener('submit', action);
  form.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || e.isComposing || e.keyCode === 229 ||
        !e.target.matches('input[type=search],input[type=number]')) return;
    e.preventDefault();
    if (!e.repeat && !button.disabled) button.click();
  });
}

let providersPromise = null;
function loadProviders() {
  // 预取回串行队列：本体同一插件只处理一个操作，直发会与列表自撞锁 409。
  // 列表成功后再预取（见 load），队列里排在列表/补丁之后，不挡秒开。
  if (providers) return Promise.resolve(providers);
  if (!providersPromise) {
    providersPromise = (async () => {
      try {
        providers = (await call('providers')).targets || {};
        return providers;
      } catch (e) {
        providersPromise = null;
        return providers || {};
      }
    })();
  }
  return providersPromise;
}

const editMetaCache = {};
async function loadEditMeta(obj) {
  const key = (obj && obj.tmdb_id) || '';
  if (key && editMetaCache[key]) return editMetaCache[key];
  let meta = {};
  try {
    meta = await call('edit_meta', { tmdb_id: (obj && obj.tmdb_id) || null,
      media_type: (obj && obj.media_type) || 'tv' });
  } catch (e) { meta = {}; }
  if (key) editMetaCache[key] = meta;
  return meta;
}

function seasonField(x, meta) {
  const cur = (x && x.season) || 0;
  const seasons = (meta && meta.seasons) || [];
  if (!seasons.length) {
    return '<div class="cd-field"><label class="cd-field-label" ' +
      'for="ed-season">追更范围（季）</label>' +
      '<input type="number" id="ed-season" min="0" step="1" ' +
      'inputmode="numeric" pattern="[0-9]*" value="' + cur + '">' +
      '<small class="cd-hint">0 = 全部季。TMDB 季数没读到，可手填季号。</small></div>';
  }
  const opts = [{ season: 0, episode_count: null }].concat(seasons);
  if (cur && !seasons.some((v) => v.season === cur)) {
    opts.push({ season: cur, episode_count: null });
  }
  return '<div class="cd-field"><label class="cd-field-label" ' +
    'for="ed-season">追更范围 <small>TMDB 共 ' + seasons.length +
    ' 季</small></label>' +
    '<select class="cd-select" id="ed-season">' + opts.map((v) =>
      '<option value="' + v.season + '"' +
      (v.season === cur ? ' selected' : '') + '>' +
      (v.season === 0 ? '全部季'
        : 'S' + String(v.season).padStart(2, '0') +
          (v.episode_count ? '（' + v.episode_count + ' 集）' : '')) +
      '</option>').join('') + '</select></div>';
}

function editForm(x, item, meta, bind) {
  meta = meta || {};
  const disks = x ? (x.targets || []).map((t) => t.provider) : ['115'];
  const points = x ? (x.max_points != null ? x.max_points : 0) : 10;
  const interval = x ? (x.interval_minutes || 360) : 360;
  const opts = [30, 60, 180, 360, 720, 1440];
  if (!opts.includes(interval)) opts.push(interval);
  const quality = x && x.quality_mixed ? 'mixed'
    : x && x.resolutions && x.resolutions[0] === '1080p' ? '1080p'
    : x && x.resolutions && x.resolutions[0] === '2160p' ? '2160p' : 'keep';
  const qualityMixedHint = quality === 'mixed'
    ? '各网盘画质不同（' + Object.entries(x.quality_values || {})
        .map(([k, v]) => (DISKS[k] || k) + ' ' +
          (v === '2160p' ? '4K 优先' : v === '1080p' ? '1080P 优先'
            : '跟随洗版')).join('、') +
      '），点选后统一改，不点保留各盘设置。' : '';
  const qualityOpts = [['keep', '跟随洗版策略'], ['2160p', '4K 优先'],
    ['1080p', '1080P 优先']];
  return '<form class="cd-form" id="cd-edit-form" novalidate>' +
    '<div class="cd-edit-title"><b>' + esc((x || item).title) + '</b></div>' +
    toggleRow('ed-enabled', !x || !!x.enabled, '启用追更',
      '关掉 = 暂停该订阅') +
    (((x || item).media_type !== 'movie')
      ? '<div id="ed-season-wrap">' + seasonField(x, meta) + '</div>' : '') +
    '<div class="cd-field"><span class="cd-field-label">转存到 ' +
    '<small>可多选，分别转存去重</small></span>' +
    '<div class="cd-disk-chips" id="ed-disk-chips">' +
    Object.entries(DISKS).map(([k, v]) =>
      '<label class="cd-disk-chip"><input type="checkbox" data-disk="' + k +
      '"' + (disks.includes(k) ? ' checked' : '') +
      '><span class="cd-disk-name">' + esc(v) +
      (providers && providers[k] && !providers[k].configured
        ? '<small>目录未配置</small>' : '') +
      '</span></label>').join('') + '</div></div>' +
    '<div class="cd-field"><span class="cd-field-label">画质偏好</span>' +
    '<div class="cd-segmented" role="group" aria-label="画质偏好">' +
    qualityOpts.map(([v, t]) =>
      '<button type="button" data-quality="' + v + '" class="' +
      (quality === v ? 'on' : '') + '" aria-pressed="' +
      (quality === v) + '">' + t + '</button>').join('') + '</div>' +
    // 隐藏 select 保留 #ed-quality 值语义，collectEdit 读值不变
    '<select id="ed-quality" class="cd-visually-hidden" tabindex="-1" ' +
    'aria-hidden="true">' +
    (quality === 'mixed'
      ? '<option value="mixed" selected>各网盘不同</option>' : '') +
    '<option value="keep"' + (quality === 'keep' ? ' selected' : '') +
    '>跟随洗版策略（按 115 整理洗版）</option>' +
    '<option value="2160p"' + (quality === '2160p' ? ' selected' : '') +
    '>4K 优先</option>' +
    '<option value="1080p"' + (quality === '1080p' ? ' selected' : '') +
    '>1080P 优先</option></select>' +
    '<small class="cd-hint" id="ed-wash-hint">' + (qualityMixedHint
      ? esc(qualityMixedHint) : meta.wash_summary
      ? '当前 115 整理洗版：' + esc(meta.wash_summary) +
        '。选 4K/1080P 优先时同集先按所选分辨率排。'
      : '跟随洗版策略 = 按 115 整理洗版。') + '</small></div>' +
    '<div class="cd-field"><label class="cd-field-label" ' +
    'for="ed-interval">检查间隔</label>' +
    '<select class="cd-select" id="ed-interval">' + opts.map((v) =>
      '<option value="' + v + '"' + (v === interval ? ' selected' : '') +
      '>' + fmtInterval(v) + '</option>').join('') + '</select></div>' +
    '<div class="cd-field"><label class="cd-field-label" ' +
    'for="ed-sharer">分享者</label>' +
    '<input type="text" id="ed-sharer" placeholder="留空不限制，默认追最新" ' +
    'value="' + esc(x ? x.sharer || '' : (bind && bind.sharer) || '') + '">' +
    '<select class="cd-select" id="ed-sharer-mode" aria-label="分享者模式">' +
    '<option value="global"' +
    (((x && x.sharer_mode) || 'global') === 'global' ? ' selected' : '') +
    '>全局优先（绑定者优先，他人更新集照样转）</option>' +
    '<option value="exclusive"' +
    ((x && x.sharer_mode) === 'exclusive' ? ' selected' : '') +
    '>独占巡检（只认该分享者）</option></select>' +
    (bind && bind.sharer
      ? '<small class="cd-hint">已从资源卡带入分享者「' + esc(bind.sharer) +
        '」' + (bind.source ? '（来源 ' + esc(bind.source) + '）' : '') +
        '，保存后生效；清空分享者即不绑定。</small>'
      : '<small class="cd-hint">全局优先不漏集；独占只巡检该分享者，停更会漏。</small>') +
    '</div>' +
    '<div class="cd-field"><label class="cd-field-label" ' +
    'for="ed-keywords">必含关键词</label>' +
    '<input type="text" id="ed-keywords" ' +
    'placeholder="例如：中字,REMUX，逗号分隔" value="' +
    esc(x ? (x.must_contain || []).join(',') : '') + '"></div>' +
    orderField('ed-order', x?.source_order, (data?.settings || settingsData || {}).source_order || '') +
    pointsField('ed-points', '积分上限', points,
      '每次自动解锁上限，每个网盘单独算。') +
    '<p class="cd-hint">保存后下次检查生效；没改的项保留各网盘原设置。</p></form>';
}

function collectEdit(x) {
  const v = {
    enabled: $('#ed-enabled').checked,
    season: $('#ed-season') ? Number($('#ed-season').value || 0) : 0,
    disks: Array.from(root.querySelectorAll('[data-disk]:checked'))
      .map((c) => c.dataset.disk),
    quality: $('#ed-quality').value,
    interval: Number($('#ed-interval').value),
    sharer: $('#ed-sharer').value,
    sharer_mode: $('#ed-sharer-mode') ? $('#ed-sharer-mode').value : 'global',
    keywords: $('#ed-keywords').value,
    points: Number($('#ed-points').value || 0) };
  const order = $('#ed-order').value;
  if (x) {
    // 只报明确改过的字段，后端据此保留各网盘独立设置
    const normKw = (t) => String(t || '').replace(/，/g, ',').split(',')
      .map((a) => a.trim()).filter(Boolean).join(',');
    const initQuality = x.quality_mixed ? 'mixed'
      : x.resolutions && x.resolutions[0] === '1080p' ? '1080p'
      : x.resolutions && x.resolutions[0] === '2160p' ? '2160p' : 'keep';
    const initDisks = (x.targets || []).map((t) => t.provider).sort().join(',');
    v.changed = [];
    if (order !== (x.source_order || '')) {
      v.source_order = order;
      v.changed.push('source_order');
    }
    if (v.enabled !== !!x.enabled) v.changed.push('enabled');
    if (v.season !== (x.season || 0)) v.changed.push('season');
    if (v.disks.slice().sort().join(',') !== initDisks) v.changed.push('disks');
    // 单独记录用户主动点选：混合状态点「跟随」也要报 changed，
    // 后端据此清订阅级+全部规则；没点只改其他字段保留各盘偏好
    if (v.quality !== initQuality ||
        ($('#ed-quality').dataset &&
         $('#ed-quality').dataset.touched === '1' &&
         v.quality !== 'mixed')) v.changed.push('quality');
    if (v.interval !== (x.interval_minutes || 360)) v.changed.push('interval');
    if (v.sharer.trim() !== (x.sharer || '') ||
        (v.sharer.trim() && v.sharer_mode !== (x.sharer_mode || 'exclusive')))
      v.changed.push('sharer');
    if (normKw(v.keywords) !== normKw((x.must_contain || []).join(','))) v.changed.push('keywords');
    if (v.points !== (x.max_points != null ? x.max_points : 0)) v.changed.push('points');
  } else v.source_order = order;
  return v;
}

let editSeq = 0;
function patchEditMeta(x, meta, seq) {
  // 慢数据回来只补季下拉/洗版提示/目录配置标注，不整表重渲染，
  // 不覆盖用户已改的季号和网盘勾选；弹窗已关/已切到别的订阅不补。
  if (seq !== editSeq || $('#cd-modal').hidden) return;
  const wrap = $('#ed-season-wrap');
  if (wrap && meta && (meta.seasons || []).length) {
    const cur = $('#ed-season')
      ? Number($('#ed-season').value || 0) : (x.season || 0);
    wrap.innerHTML = seasonField({ ...x, season: cur }, meta);
  }
  const hint = $('#ed-wash-hint');
  if (hint && meta && meta.wash_summary &&
      !($('#ed-quality') && $('#ed-quality').value === 'mixed')) {
    hint.textContent = '当前 115 整理洗版：' + meta.wash_summary +
      '。选 4K/1080P 优先时同集先按所选分辨率排。';
  }
  const chips = $('#ed-disk-chips');
  if (chips && providers) {
    const checked = new Set(Array.from(
      chips.querySelectorAll('[data-disk]:checked'))
      .map((c) => c.dataset.disk));
    chips.innerHTML = Object.entries(DISKS).map(([k, v]) =>
      '<label class="cd-disk-chip"><input type="checkbox" data-disk="' + k +
      '"' + (checked.has(k) ? ' checked' : '') +
      '><span class="cd-disk-name">' + esc(v) +
      (providers[k] && !providers[k].configured
        ? '<small>目录未配置</small>' : '') +
      '</span></label>').join('');
  }
}

function openEdit(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  // 先用已有数据秒开弹窗：providers/edit_meta 是慢接口
  // （edit_meta 要读 TMDB 季数+洗版策略），串行等完才弹要 2-3 秒。
  // 改并行异步补，缓存命中时直接带上。
  const seq = ++editSeq;
  const cached = (x.tmdb_id && editMetaCache[x.tmdb_id]) || {};
  modal('编辑订阅', editForm(x, null, cached),
    '<button type="button" class="cd-btn" id="ed-cancel">取消</button>' +
    '<button type="button" class="cd-btn primary" id="ed-save">保存修改</button>');
  wireFormEnhancements($('#cd-modal-body'));
  Promise.all([loadProviders(), loadEditMeta(x)])
    .then(([, meta]) => patchEditMeta(x, meta, seq))
    .catch(() => {});
  $('#ed-cancel').addEventListener('click', closeModal);
  $('#ed-save').addEventListener('click', async () => {
    if (!validateNonNeg($('#ed-points'))) { $('#ed-points').focus(); return; }
    const payload = collectEdit(x);
    activeOps++;
    try {
      const r = await call('edit_sub', { id: id, ...payload });
      closeModal();
      // 用后端回执+本次表单值更新本地这一张卡，不整页重拉列表/记录
      const x = (data.subs || []).find((v) => v.id === id);
      if (x) {
        x.enabled = r.enabled != null ? r.enabled : payload.enabled;
        x.interval_minutes = r.interval_minutes || payload.interval;
        x.max_points = r.max_points != null ? r.max_points : payload.points;
        x.sharer = payload.sharer;
        x.sharer_mode = payload.sharer_mode;
        x.source_order = r.source_order ?? payload.source_order ?? x.source_order;
        x.season = payload.season;
        x.must_contain = String(payload.keywords || '')
          .replace(/，/g, ',').split(',').map((v) => v.trim()).filter(Boolean);
        if (payload.changed && payload.changed.includes('quality')) {
          x.resolutions = payload.quality === 'keep'
            ? [] : [payload.quality];
        }
        const have = {};
        (x.targets || []).forEach((t) => { have[t.provider] = t; });
        const disks = (r.disks && r.disks.length) ? r.disks : payload.disks;
        const pointsChanged = !payload.changed || payload.changed.includes('points');
        x.targets = disks.map((d) => ({ provider: d,
          have_ep: (have[d] || {}).have_ep || 0,
          have_season: (have[d] || {}).have_season || null,
          max_points: pointsChanged ? payload.points
            : ((have[d] || {}).max_points != null ? have[d].max_points : payload.points) }));
        mutationSeq++;
        replaceCard(x);
      }
      TTD.notify(r.message, 'success');
    } catch (e) { TTD.notify(e.message || '保存失败', 'error'); }
    finally { activeOps--; }
  });
}

function finishedName(x) {
  return esc(x.title) + (x.year ? ' (' + esc(x.year) + ')' : '') +
    (x.season ? ' · 第 ' + esc(x.season) + ' 季' : '') +
    (x.finished_stopped ? '' : ' · 继续洗版') +
    ' · ' + (x.targets || []).map(t => esc(DISKS[t.provider] || t.provider)).join('、');
}
function chooseFinished(shown) {
  const items = shown.filter(x => isFinished(x) && x.rule_version && !x.progress_pending);
  if (!items.length || data.inventory_incomplete || data.patch_failed || data.patch_pending) {
    TTD.notify('请先刷新并等待库存核对完成', 'warning'); return;
  }
  modal('选择已完结订阅',
    '<label class="cd-choice"><input type="checkbox" id="cd-all-finished">全选当前结果（' +
    items.length + ' 部）</label>' +
    (items.length === shown.length ? '' : '<p>核对中的订阅暂不可选</p>') +
    items.map((x,i) => '<label class="cd-choice"><input type="checkbox" data-finished="' +
      i + '"><span>' + finishedName(x) + '</span></label>').join(''),
    '<button type="button" class="cd-btn primary" id="cd-bulk-review" disabled>下一步</button>');
  const all = $('#cd-all-finished'), review = $('#cd-bulk-review');
  const boxes = [...root.querySelectorAll('[data-finished]')];
  const selected = () => boxes.filter(b => b.checked).map(b => items[Number(b.dataset.finished)]);
  const update = () => {
    const n = selected().length;
    all.checked = n === boxes.length; all.indeterminate = n > 0 && !all.checked;
    review.disabled = !n; review.textContent = '下一步 · 已选 ' + n + ' 部';
  };
  all.onchange = () => { boxes.forEach(b => { b.checked = all.checked; }); update(); };
  boxes.forEach(b => { b.onchange = update; });
  review.onclick = () => {
    const picked = selected();
    if (!picked.length) return;
    modal('确认取消 ' + picked.length + ' 部订阅？',
      '<p>将移除以下订阅和关联候选记录，停止后续追更及洗版。网盘文件保留。</p>' +
      picked.map(x => '<div class="cd-choice">' + finishedName(x) + '</div>').join(''),
      '<button type="button" class="cd-btn danger" id="cd-bulk-ok">确认取消 ' + picked.length + ' 部</button>');
    $('#cd-bulk-ok').onclick = (event) => cancelFinished(picked, event.currentTarget);
  };
}
async function cancelFinished(items, button) {
  if (button.disabled) return;
  button.disabled = true;
  activeOps++; mutationSeq++;
  let done = 0, error = '';
  try {
    for (const x of items) {
      if (overlay.hidden || !button.isConnected || root.isConnected === false) break;
      button.textContent = '取消中 ' + (done + 1) + '/' + items.length + ' · 关闭可停止后续操作';
      const res = await call('delete_sub', {id:x.id, finished_only:true,
        expected_rule:x.rule_version, expected_title:x.title});
      if (res?.id !== x.id) throw new Error('未收到明确回执，请刷新核对');
      data.subs = data.subs.filter(s => s.id !== x.id);
      done++;
    }
  } catch (err) { error = err.message || '结果未确认，请刷新核对'; }
  finally {
    activeOps--; mutationSeq++;
    if (button.isConnected && !overlay.hidden) closeModal();
    if (tab === 'subs') renderSubs();
    const rest = items.length - done;
    TTD.notify('已取消 ' + done + ' 部' + (rest ? '，剩余 ' + rest + ' 部未确认' : '') +
      (error ? ' · ' + error : ''), rest ? 'warning' : 'success');
  }
}

function confirmDelete(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  modal('取消订阅', '<p>将移除《' + esc(x.title) +
    '》和关联候选记录，已转存的网盘文件会保留。</p>',
    '<button type="button" class="cd-btn" id="del-cancel">取消</button>' +
    '<button type="button" class="cd-btn danger" id="del-ok">确认取消订阅</button>');
  $('#del-cancel').addEventListener('click', closeModal);
  $('#del-ok').addEventListener('click', async (ev) => {
    if (ev.currentTarget.disabled) return;
    ev.currentTarget.disabled = true; // 防连点重复取消
    activeOps++;
    try {
      const r = await call('delete_sub', { id: id });
      closeModal();
      if (data) data.subs = (data.subs || []).filter((v) => v.id !== id);
      mutationSeq++;
      removeCard(id);
      TTD.notify(r.message, 'success');
    } catch (e) { TTD.notify(e.message || '删除失败', 'error'); }
    finally { activeOps--; }
  });
}

function confirmClear(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  modal('清除转存记录', '<p>清除《' + esc(x.title) +
    '》的本地进度、集数、完结、画质和已转存记录，清除前会自动备份。</p>' +
    '<p>保留订阅、网盘文件、STRM、待核对记录和栖影未完成的解锁与转存。' +
    '下次检查会重新核对库存，未入库的资源可能再次转存。</p>',
    '<button type="button" class="cd-btn" id="clr-cancel">取消</button>' +
    '<button type="button" class="cd-btn danger" id="clr-ok">确认清除记录</button>');
  $('#clr-cancel').addEventListener('click', closeModal);
  $('#clr-ok').addEventListener('click', async (ev) => {
    const button = ev.currentTarget;
    if (button.disabled) return;
    button.disabled = true;
    activeOps++;
    let cleared = false;
    try {
      const r = await call('clear_records', { id: id });
      closeModal();
      mutationSeq++;
      historyData = null;
      // 本地旧卡进度同步清零，防轻量刷新弱合并把错季进度带回
      x.targets = (x.targets || []).map((t) => (
        { provider: t.provider, have_ep: 0, have_season: null,
          missing_eps: [], waiting_eps: [] }));
      x.finished_stopped = false; x.finished_confirmed = false;
      x.pending_finish = false; x.finished_seasons = [];
      x.pending = 0;
      cleared = true;
      TTD.notify(r.message, 'success');
    } catch (e) { TTD.notify(e.message || '清除失败', 'error'); }
    finally {
      activeOps--;
      if (!cleared) button.disabled = false;
    }
    if (cleared) refreshSubs({ force: true });
  });
}

function confirmCheck(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  modal('立即检查', '<p>检查《' + esc(x.title) +
    '》。插件统一检查转存，按集数去重和积分上限，可能扣分。</p>',
    '<button type="button" class="cd-btn" id="chk-cancel">取消</button>' +
    '<button type="button" class="cd-btn primary" id="chk-ok">确认立即检查</button>');
  $('#chk-cancel').addEventListener('click', closeModal);
  $('#chk-ok').addEventListener('click', async (ev) => {
    if (ev.currentTarget.disabled) return;
    ev.currentTarget.disabled = true; // 快速点击只提交一次
    ev.currentTarget.textContent = '等待提交…';
    activeOps++;
    try {
      const r = await call('check_sub', { id: id }, () => {
        // 真正发出才切已开始/检查中，排队时不冒充已提交
        closeModal();
        x.status = 'running';
        mutationSeq++;
        replaceCard(x);
        TTD.notify('已开始检查：《' + x.title + '》，结果看追更记录',
          'success');
      });
      if (r.message && r.message.indexOf('已开始检查') !== 0)
        TTD.notify(r.message, 'success');
      // 后台跑完静默刷列表/记录看结果
      setTimeout(() => refreshSubs(), 6000);
      setTimeout(() => refreshSubs(), 15000);
      pollHistorySoon();
    } catch (e) {
      TTD.notify(e.message || '检查失败', 'error');
      const btn = $('#chk-ok');
      if (btn && !$('#cd-modal').hidden) {
        btn.disabled = false;
        btn.textContent = '确认立即检查';
      }
    } finally { activeOps--; }
  });
}

async function openAdd(prefill) {
  const type = prefill && prefill.media_type === 'movie' ? 'movie' : 'tv';
  modal('添加订阅',
    '<form class="cd-form" id="cd-search-form"><div class="cd-checks">' +
    '<label><input type="radio" name="add-type" value="tv"' +
    (type === 'tv' ? ' checked' : '') + '> 剧集</label>' +
    '<label><input type="radio" name="add-type" value="movie"' +
    (type === 'movie' ? ' checked' : '') + '> 电影</label></div>' +
    '<label>片名<input type="search" id="add-q" placeholder="输入影视名称" value="' +
    esc(prefill ? prefill.title || '' : '') + '"></label>' +
    (prefill && prefill.year
      ? '<p class="cd-hint">来自详情页：' + esc(prefill.title) + '（' +
        esc(prefill.year) + '），请核对年份。</p>' : '') +
    (prefill && prefill.sharer
      ? '<p class="cd-hint">将绑定分享者「' + esc(prefill.sharer) + '」' +
        (prefill.source ? '（来源 ' + esc(prefill.source) + '）' : '') +
        '，选作品后在表单确认，可清空。</p>' : '') +
    '<div><button type="button" id="cd-search-now" class="cd-btn primary">搜索</button></div></form>' +
    '<div id="add-results" class="cd-results"></div>', '');
  const doSearch = async () => {
    const seq = ++searchSeq;
    const box = $('#add-results');
    if (!box) return;
    box.innerHTML = '<div class="cd-loading">正在搜索…</div>';
    try {
      const mediaType = root.querySelector('[name=add-type]:checked').value;
      const r = await call('search_media',
        { q: $('#add-q').value, media_type: mediaType });
      if (seq !== searchSeq || $('#cd-modal').hidden) return; // 旧结果不覆盖新输入
      const items = r.items || [];
      box.innerHTML = items.length ? items.map((it, i) =>
        '<button type="button" class="cd-result" data-pick="' + i + '">' +
        posterImg(it.poster_url) +
        '<span><b>' + esc(it.title) + '</b><small>' +
        esc([it.year, it.media_type === 'movie' ? '电影' : '剧集']
          .filter(Boolean).join(' · ')) + '</small></span></button>').join('')
        : '<div class="cd-empty">没有找到作品</div>';
      box.querySelectorAll('[data-pick]').forEach((b) =>
        b.addEventListener('click', () => openAddForm(
          items[Number(b.dataset.pick)],
          prefill && prefill.sharer
            ? { sharer: prefill.sharer, source: prefill.source || '' }
            : null)));
    } catch (err) {
      if (seq !== searchSeq || $('#cd-modal').hidden) return;
      box.innerHTML = '<div class="cd-empty">' + esc(err.message || '搜索失败') + '</div>';
    }
  };
  // 输入防抖 300ms：停打 300ms 才搜；中文输入法组字中不搜，组字结束再排
  const scheduleSearch = () => {
    if (searchTimer) clearTimeout(searchTimer);
    if (!$('#add-q').value.trim()) {
      searchSeq++;
      $('#add-results').innerHTML = '';
      return;
    }
    searchTimer = setTimeout(doSearch, 300);
  };
  $('#add-q').addEventListener('input', (e) => {
    if (!e.isComposing) scheduleSearch();
  });
  $('#add-q').addEventListener('compositionend', scheduleSearch);
  root.querySelectorAll('[name=add-type]').forEach((r) =>
    r.addEventListener('change', scheduleSearch));
  bindFormAction($('#cd-search-form'), $('#cd-search-now'), (e) => {
    e.preventDefault();
    if (searchTimer) { clearTimeout(searchTimer); searchTimer = null; }
    doSearch();
  });
  if (prefill && prefill.title) doSearch();
}

async function openAddForm(item, bind) {
  const [meta] = await Promise.all([loadEditMeta(item), loadProviders()]);
  modal('确认订阅', editForm(null, item, meta, bind),
    '<button type="button" class="cd-btn" id="add-cancel">取消</button>' +
    '<button type="button" class="cd-btn primary" id="add-save">开启自动追更</button>');
  wireFormEnhancements($('#cd-modal-body'));
  $('#add-cancel').addEventListener('click', closeModal);
  $('#add-save').addEventListener('click', async () => {
    if (!validateNonNeg($('#ed-points'))) { $('#ed-points').focus(); return; }
    activeOps++;
    let released = false;
    try {
      const r = await call('add_sub', { item: item, ...collectEdit() });
      closeModal();
      tab = 'subs';
      root.querySelectorAll('[data-tab]').forEach((x) =>
        x.classList.toggle('on', x.dataset.tab === 'subs'));
      mutationSeq++;
      activeOps--; released = true; // 列表局部刷新前先释放写锁
      const ok = await refreshSubs({ force: true });
      if (!ok && data) renderSubs();
      TTD.notify(r.message + (ok ? '' : '（列表刷新失败，请点刷新）'), 'success');
    } catch (e) { TTD.notify(e.message || '添加失败', 'error'); }
    finally { if (!released) activeOps--; }
  });
}

let pendingTaking = false;
// pending 待添加只由 pending_add 明确入口取走：列表/补丁不消费，
// 页面就绪（订阅页、没在编辑）时才取，取到直接打开添加。
async function takePendingAdd() {
  if (pendingTaking || tab !== 'subs' || isEditing()) return;
  pendingTaking = true;
  try {
    const r = await call('pending_add');
    if (r && r.pending && r.pending.title
        && tab === 'subs' && !isEditing()) openAdd(r.pending);
  } catch (e) { /* 取不到下次刷新再取，不挡列表 */ }
  finally { pendingTaking = false; }
}
// next_check_at/next_check_due 不进弱合并/补丁覆盖：下次检查
// 每次按当前账本现算，旧值覆盖回来会首屏误报已到期。
const PATCH_FIELDS = ['targets', 'next_episode', 'pending',
  'finished_stopped', 'finished_confirmed', 'pending_finish', 'finished_seasons',
  'status'];
const isEmptyVal = (v) => v == null || v === ''
  || (Array.isArray(v) && !v.length)
  || (typeof v === 'object' && !Object.keys(v).length);
// 轻量列表/补丁的空值不覆盖上次完整进度：逐字段空守卫，
// targets 逐盘比 have_ep，轻量账本进度弱于补丁库存进度时
// 保留上次那盘（补丁回来再更新；补丁失败也保留上次有效值）。
function mergeProgress(prev, next) {
  if (!prev || !next) return next;
  // 最近核对/更新失败标记跨轻量刷新保留，补丁成功才更新
  if (prev.checked_at && (!next.checked_at
      || prev.checked_at > next.checked_at)) {
    next.checked_at = prev.checked_at;
  }
  if (prev.patch_failed) next.patch_failed = true;
  if (prev.inventory_incomplete) next.inventory_incomplete = true;
  const byId = new Map((prev.subs || []).map((x) => [x.id, x]));
  for (const sub of next.subs || []) {
    const old = byId.get(sub.id);
    if (!old) continue; // 新增不继承
    // 规则版本变更（目标盘/季/TMDB 变了）不继承旧核对内容；
    // 删除的订阅不在 next 里，自然不继承。
    if (old.rule_version && sub.rule_version
        && old.rule_version !== sub.rule_version) continue;
    if (!old.progress_pending && sub.progress_pending
        && (old.verified_at || old.targets)) {
      sub.progress_pending = false;
    }
    for (const k of PATCH_FIELDS) {
      if (k === 'targets') continue;
      const weak = isEmptyVal(sub[k])
        || (k === 'pending' && !sub[k] && old[k])
        || (k === 'pending_finish' && !sub[k] && old[k]);
      if (weak && !isEmptyVal(old[k])) sub[k] = old[k];
    }
    const oldT = new Map((old.targets || []).map((t) => [t.provider, t]));
    sub.targets = (sub.targets || []).map((t) => {
      const o = oldT.get(t.provider);
      if (!o) return t;
      const season = Number(t.have_season) || 0;
      const oldSeason = Number(o.have_season) || 0;
      if (Number(sub.season) && Number(sub.season) !== oldSeason) return t;
      // 全季进度先比季号，避免 S01E24 压过 S02E01。
      if (oldSeason > season || (oldSeason === season && (
          (t.have_ep || 0) < (o.have_ep || 0)
          || (!t.have_complete && o.have_complete
              && (t.have_ep || 0) <= (o.have_ep || 0))))) {
        return { ...o, max_points: t.max_points };
      }
      if (oldSeason === season && o.season_total >= (t.have_ep || 0) && o.season_total && !t.season_total) {
        return { ...t, season_total: o.season_total,
          have_complete: o.have_complete,
          have_complete_ep: o.have_complete_ep,
          have_complete_unknown: false };
      }
      return t;
    });
    if (!sub.poster_url && old.poster_url) sub.poster_url = old.poster_url;
  }
  return next;
}
function subsSig(d) {
  return JSON.stringify({ subs: (d && d.subs) || [],
    settings: (d && d.settings) || {} });
}
// 只刷订阅列表局部：数据没变不重渲染（不闪海报/不丢滚动/不关菜单）；
// 弹窗/输入/菜单/后台标签页/写操作中一律跳过（force 仅手动刷新与添加后用）
// 异步补丁：库存对账/TMDB 下次更新后到，只补进度类字段，
// seq 守卫防过期补丁覆盖用户已改设置
function applyListPatch(patch, seq, mseq) {
  if (seq !== listSeq || mseq !== mutationSeq || !data) return false;
  const byId = new Map((data.subs || []).map((x) => [x.id, x]));
  let changed = false;
  for (const p of (patch && patch.subs) || []) {
    const cur = byId.get(p.id);
    if (!cur || (cur.rule_version && p.rule_version && cur.rule_version !== p.rule_version)) continue;
    if (p.rule_version) cur.rule_version = p.rule_version;
    if (cur.progress_pending && !patch.inventory_incomplete) {
      cur.progress_pending = false;
      changed = true;
    }
    cur.verified_at = patch.checked_at || cur.verified_at;
    for (const k of PATCH_FIELDS) {
      if (patch.inventory_incomplete &&
          ['finished_stopped', 'finished_confirmed', 'finished_seasons', 'pending_finish'].includes(k)) continue;
      // 完整新核对以补丁为准，可修正集数（不永久取最大）；
      // 未标 verified 的旧补丁才用弱进度保留上次有效值。
      if (k === 'targets' && !patch.verified
          && (p.targets || []).length
          && (cur.targets || []).length) {
        const merged = mergeProgress(
          { subs: [cur] }, { subs: [{ ...p }] }).subs[0].targets;
        if (JSON.stringify(cur.targets) !== JSON.stringify(merged)) {
          cur.targets = merged; changed = true;
        }
        continue;
      }
      if (JSON.stringify(cur[k]) !== JSON.stringify(p[k])) {
        cur[k] = p[k]; changed = true;
      }
    }
    if (!cur.poster_url && p.poster_url) {
      cur.poster_url = p.poster_url; changed = true;
    }
  }
  data.patch_pending = false;
  data.patch_failed = false;
  data.inventory_incomplete = !!patch.inventory_incomplete;
  if (patch.checked_at) data.checked_at = patch.checked_at;
  updateSummary();
  if (changed && tab === 'subs' && !isEditing()) {
    const y = window.scrollY || 0;
    renderSubs();
    if (y) window.scrollTo(0, y);
  }
  return changed;
}
async function fetchListPatch(seq, mseq, attempt = 0) {
  try {
    const patch = data?.background_patch
      ? await call('list_subs_patch', {background:true}) : await call('list_subs_patch');
    if (seq !== listSeq || mseq !== mutationSeq || !data) return;
    if (patch?.waiting && attempt < 100) {
      setTimeout(() => {
        if (root.isConnected !== false && seq === listSeq && mseq === mutationSeq &&
            !document.hidden && tab === 'subs') fetchListPatch(seq, mseq, attempt + 1);
      }, attempt < 2 ? 1200 : 3000);
      return;
    }
    if (patch?.stale) { data.patch_failed = true; data.patch_pending = false; updateSummary(); return; }
    if (patch?.failed || patch?.waiting) throw new Error('核对未完成');
    applyListPatch(patch, seq, mseq);
  } catch (e) {
    // 补丁失败保留上次有效值并标明，汇总显示最近核对时间
    if (data && seq === listSeq) {
      data.patch_failed = true;
      data.patch_pending = false;
      updateSummary();
    }
  }
}
async function refreshSubs(opts) {
  opts = opts || {};
  if (refreshing || activeOps > 0) return false;
  if (!opts.force && (tab !== 'subs' || isEditing() || document.hidden)) {
    return false;
  }
  refreshing = true;
  const seq = mutationSeq;
  const lseq = ++listSeq;
  try {
    const next = mergeProgress(data,
      await call('list_subs', { light: true }));
    if (seq !== mutationSeq) return false; // 期间有写操作，旧结果作废
    const changed = subsSig(next) !== subsSig(data);
    data = next;
    banner(data.settings);
    if (tab === 'subs' && (changed || opts.force)) {
      const y = window.scrollY || 0;
      renderSubs();
      if (y) window.scrollTo(0, y);
    }
    fetchListPatch(lseq, seq);
    // 详情页刚记录的待添加作品：明确入口取走，不被自动刷新吞掉
    takePendingAdd();
    return true;
  } catch (e) {
    if (opts.manual) TTD.notify(e.message || '刷新失败', 'error');
    return false;
  } finally { refreshing = false; }
}
async function refreshHistory(opts) {
  opts = opts || {};
  if (refreshing || activeOps > 0) return false;
  if (!opts.force && (tab !== 'history' || isEditing() ||
      document.hidden)) return false;
  refreshing = true;
  try {
    const next = await readHistoryPages();
    if (histFilter === 'ledger') Object.assign(next, await readHistoryPages('ledger'));
    const changed = JSON.stringify(next) !== JSON.stringify(historyData);
    historyData = next;
    if (tab === 'history' && changed) {
      const y = window.scrollY || 0;
      renderHistory(next);
      if (y) window.scrollTo(0, y);
    }
    return true;
  } catch (e) {
    if (opts.manual) TTD.notify(e.message || '读取记录失败', 'error');
    return false;
  } finally { refreshing = false; }
}
let histPollUntil = 0;
function pollHistorySoon() {
  // 点了检查后记录页自动刷：先看到「检查中」，跑完原地变结果
  histPollUntil = Date.now() + 180000;
  [800, 3000, 7000, 15000, 30000, 60000].forEach((ms) =>
    setTimeout(() => { if (tab === 'history') refreshHistory({ force: true }); }, ms));
}
async function loadSettings() {
  // 设置页只读本地配置：未填令牌/令牌失效/本体离线也能打开
  try {
    const r = await call('get_settings');
    settingsData = r.settings;
    if (data) data.settings = r.settings;
  } catch (e) {
    if (tab === 'settings') {
      $('#cd-main').innerHTML = '<div class="cd-empty">暂时无法读取设置，请点刷新重试</div>';
    }
    return;
  }
  if (tab !== 'settings') return;
  banner((data && data.settings) || settingsData);
  renderSettings();
}
let firstLoading = false, firstRetry = null;
async function load() {
  if (firstLoading || data) return;
  firstLoading = true;
  const waiting = firstRetry !== null;
  clearTimeout(firstRetry);
  firstRetry = null;
  if (!waiting || !$('#cd-main').querySelector('.cd-empty')) {
    $('#cd-main').innerHTML = skeletonHtml(tab === 'history' ? 'logs' : 'cards');
  }
  try {
    data = mergeProgress(data,
      await call('list_subs', { light: true }));
    fetchListPatch(++listSeq, mutationSeq);
    // providers 不预取：编辑/添加时再取，不挡列表与用户操作
    banner(data.settings);
    if (tab === 'subs') renderSubs();
    else if (tab === 'settings') { if (!$('#cd-settings-form')) renderSettings(); }
    else {
      if (!historyData) $('#cd-main').innerHTML = skeletonHtml('logs');
      historyData = await readHistoryPages();
      if (tab === 'history') renderHistory(historyData);
    }
    takePendingAdd();
  } catch (e) {
    if (tab !== 'subs' || data || root.isConnected === false) return;
    if (e && e.code === 'PLUGIN_BUSY') {
      $('#cd-summary').textContent = '后台任务运行中';
      $('#cd-main').innerHTML = '<div class="cd-empty" role="status"><strong>正在等待后台任务</strong>' +
        '列表会自动刷新，也可以点上方「刷新」重试。</div>';
      firstRetry = setTimeout(() => {
        if (root.isConnected !== false && tab === 'subs' && !data &&
            !document.hidden && !isEditing()) load();
      }, 10000);
      return;
    }
    $('#cd-summary').textContent = '加载失败';
    $('#cd-main').innerHTML = '<div class="cd-empty"><strong>加载失败</strong>' +
      esc(e.message || '请检查令牌设置后刷新。') + '</div>';
  } finally { firstLoading = false; }
}

root.querySelectorAll('[data-tab]').forEach((b) =>
  b.addEventListener('click', async () => {
    if (tab === 'settings' && $('#cd-save-bar')?.dataset.dirty === 'true') {
      $('#cd-save-bar').scrollIntoView({block:'center'});
      TTD.notify('请先保存或撤销设置改动', 'warning');
      return;
    }
    tab = b.dataset.tab;
    updateSummary();
    $('#cd-toolbar').hidden = tab !== 'subs';
    root.querySelectorAll('[data-tab]').forEach((x) =>
      x.classList.toggle('on', x === b));
    if (tab === 'subs') { if (data) renderSubs(); else load(); return; }
    if (tab === 'settings') { if (data && data.settings) renderSettings(); else loadSettings(); return; }
    if (historyData) { // 先用缓存秒开，再静默更新（展开着记录时不打扰）
      renderHistory(historyData);
      refreshHistory();
    } else {
      $('#cd-main').innerHTML = skeletonHtml('logs');
      if (!await refreshHistory({ force: true, manual: true }) && tab === 'history' && !historyData) {
        $('#cd-main').innerHTML =
          '<div class="cd-empty"><strong>记录加载失败</strong>请点右上「刷新」重试。</div>';
      }
    }
  }));

$('#cd-refresh').addEventListener('click', async () => {
  if (tab === 'settings' && $('#cd-save-bar')?.dataset.dirty === 'true') {
    $('#cd-save-bar').scrollIntoView({block:'center'});
    TTD.notify('请先保存或撤销设置改动', 'warning');
    return;
  }
  const btn = $('#cd-refresh');
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = '刷新中…';
  try {
    if (tab === 'subs' && !data) await load();
    else if (tab === 'subs') await refreshSubs({ force: true, manual: true });
    else if (tab === 'history') await refreshHistory({ force: true, manual: true });
    else await loadSettings();
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
});
$('#cd-add').addEventListener('click', openAdd);
let runSubmitting = false;
$('#cd-run').addEventListener('click', async () => {
  if (runSubmitting) return; // 快速点击只提交一次
  runSubmitting = true;
  const btn = $('#cd-run');
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = '等待提交…';
  try {
    const r = await call('run_now', {},
      () => { btn.textContent = '已开始…'; });
    TTD.notify(r.message, 'success');
    refreshSubs();
    pollHistorySoon();
    if (tab === 'history') refreshHistory({ force: true });
  } catch (e) {
    const msg = String((e && e.message) || e || '');
    TTD.notify(/网络|超时|timeout|fetch|failed/i.test(msg)
      ? '检查请求超时，可能仍在处理，请稍后看追更记录'
      : msg || '操作失败', 'error');
    if (tab === 'history') refreshHistory({ force: true });
  } finally {
    runSubmitting = false;
    btn.disabled = false;
    btn.textContent = old;
  }
});
// 自动刷新：每 45 秒只刷订阅列表局部；编辑弹窗/输入中/菜单开着/页面隐藏时跳过
const autoTimer = setInterval(() => {
  if (root.isConnected === false) { clearInterval(autoTimer); return; }
  if (tab !== 'subs' || document.hidden || isEditing()) return;
  if (data) refreshSubs();
  else load();
}, AUTO_REFRESH_MS);
// 记录页有「检查中」时 5 秒自动刷，结束原地更新不重复；展开着不打扰
const histTimer = setInterval(() => {
  if (root.isConnected === false) { clearInterval(histTimer); return; }
  if (tab !== 'history' || document.hidden) return;
  const running = ((historyData && historyData.items) || [])
    .some((it) => it.status === 'running');
  if (running || Date.now() < histPollUntil) refreshHistory();
}, 5000);
root.addEventListener('error', (e) => {
  const img = e.target;
  if (!img || img.tagName !== 'IMG') return;
  // 海报 w342 首图，失败逐级重试 w500 -> 原图，仍失败才移除露标题
  const orig = img.dataset.poster || '';
  const step = Number(img.dataset.retry || 0);
  if (orig && step < 2) {
    img.dataset.retry = step + 1;
    img.src = step === 0 ? posterSrc(orig, 'w500') : orig;
  } else img.remove();
}, true);


$('#cd-main').addEventListener('click', (e) => {
  const poster = e.target.closest('[data-poster-sub]');
  if (poster) { openSubHistory(Number(poster.dataset.posterSub)); return; }
  const b = e.target.closest('[data-act]');
  if (!b) { root.querySelectorAll('.cd-menu').forEach((m) => { m.hidden = true; }); return; }
  const id = Number(b.dataset.id), act = b.dataset.act;
  if (act === 'more') {
    const menu = b.parentElement.querySelector('.cd-menu');
    const was = menu.hidden;
    root.querySelectorAll('.cd-menu').forEach((m) => { m.hidden = true; });
    menu.hidden = !was;
    if (!menu.hidden) {
      // 菜单按视口钳位：左列卡菜单不溢出屏幕左缘被裁
      menu.style.right = '0px';
      const r = menu.getBoundingClientRect();
      if (r.left < 8) menu.style.right = (r.left - 8) + 'px';
      else if (r.right > window.innerWidth - 8)
        menu.style.right = (r.right - window.innerWidth + 8) + 'px';
    }
    return;
  }
  root.querySelectorAll('.cd-menu').forEach((m) => { m.hidden = true; });
  if (act === 'edit') openEdit(id);
  else if (act === 'check') confirmCheck(id);
  else if (act === 'delete') confirmDelete(id);
  else if (act === 'clear') confirmClear(id);
  else if (act === 'toggle') toggle(b, id);
});
$('#cd-main').addEventListener('keydown', (e) => {
  const poster = e.target.closest && e.target.closest('[data-poster-sub]');
  if (poster && (e.key === 'Enter' || e.key === ' ')) {
    e.preventDefault();
    openSubHistory(Number(poster.dataset.posterSub));
  }
});
const idleSelect = $('#cd-idle-days');
idleSelect.innerHTML = Array.from({length:9}, (_,i) => '<option>' + (i+7) + '</option>').join('');
let idleTouched = false;
if (TTD.getState) Promise.resolve(TTD.getState()).then(s => {
  if (!idleTouched && Number.isInteger(s?.idleDays) && s.idleDays >= 7 && s.idleDays <= 15) {
    idleDays = s.idleDays; idleSelect.value = String(idleDays);
    if (data && tab === 'subs' && subFilter === 'idle') renderSubs();
  }
}).catch(()=>{});
idleSelect.addEventListener('change', () => {
  idleTouched = true;
  idleDays = Math.min(15, Math.max(7, Number(idleSelect.value) || 7));
  if (data && tab === 'subs') renderSubs();
  if (TTD.setState) Promise.resolve(TTD.setState({idleDays})).catch(() =>
    TTD.notify('本次筛选已生效，天数偏好未保存', 'warning'));
});
root.querySelectorAll('[data-filter]').forEach((b) =>
  b.addEventListener('click', () => {
    subFilter = b.dataset.filter;
    $('#cd-idle-tools').hidden = subFilter !== 'idle';
    root.querySelectorAll('[data-filter]').forEach((x) => x.classList.toggle('on', x === b));
    if (data) renderSubs();
  }));
$('#cd-search').addEventListener('input', (e) => {
  subQuery = e.target.value || '';
  if (data && tab === 'subs') renderSubs();
});
const searchToggle = $('#cd-search-toggle'), searchRow = $('#cd-search-row'), searchInput = $('#cd-search');
function setSearchOpen(open) {
  searchRow.hidden = !open;
  searchToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
  searchToggle.classList.toggle('on', open || !!subQuery);
  if (open) searchInput.focus();
}
searchToggle.addEventListener('click', () => setSearchOpen(searchRow.hidden));
$('#cd-search-close').addEventListener('click', () => {
  if (subQuery) { subQuery = ''; searchInput.value = ''; if (data && tab === 'subs') renderSubs(); }
  setSearchOpen(false);
});
searchInput.addEventListener('keydown', (e) => { if (e.key === 'Escape') $('#cd-search-close').click(); });

load();
