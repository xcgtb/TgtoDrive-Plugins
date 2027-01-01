"""追更表单优雅交互静态断言：只改呈现，不改字段名/id/payload。"""
import pathlib, shutil, subprocess

root = pathlib.Path(__file__).parents[1]
js = (root / 'page.js').read_text()
css = (root / 'page.css').read_text()


def test_settings_grouped_toggles_ids_kept():
    assert '总开关与联动' in js
    assert '积分与令牌' not in js  # 令牌只在实用工具，侧栏隐藏
    assert '令牌配置只在实用工具，侧栏隐藏令牌区' in js
    assert 'cd-group' in js and '.cd-group' in css
    # iOS 式 toggle 保留 input checkbox 语义与原 id
    assert "toggleRow('set-enabled'" in js
    for i in ('set-hd-enabled', 'set-ps-enabled', 'set-jy-enabled',
              'set-offline-enabled', 'set-complete-stop', 'ed-enabled'):
        assert f"toggleRow('{i}'" in js
    assert '<input type="checkbox" id="' in js and 'cd-switch' in js
    assert '.cd-switch input:checked + i' in css


def test_save_bar_dirty_only():
    assert 'cd-save-bar' in js and '有未保存改动' in js
    assert 'id="cd-save-bar" data-dirty="false"' in js  # 未改动时按钮禁用
    assert 'savedSnap' in js and 'const dirty = snap() !== savedSnap' in js
    assert "form.addEventListener('change',refreshSaveBar)" in js
    assert 'cd-save-revert' in js  # 可撤销改动
    assert "TTD.notify('已保存'" in js  # 保存成功提示
    assert '.cd-save-bar{position:static' in css and '.cd-save-bar button:disabled' in css


def test_password_eye_and_clear_toggle():
    assert 'data-pw-toggle' in js and 'cd-pw-eye' in js
    assert "input.type = show ? 'text' : 'password'" in js
    assert 'function passwordField(' in js  # 组件保留，侧栏不再渲染令牌框
    assert '<input type="hidden" id="set-token"' in js
    assert '<input type="hidden" id="set-hd-token"' in js
    assert 'id="set-hd-clear" hidden' in js
    assert '.cd-clear-toggle:has(input:checked)' in css


def test_points_stepper_validation():
    assert 'cd-stepper' in js and 'data-step=' in js
    assert 'inputmode="numeric"' in js and 'data-nonneg' in js
    assert '<input type="hidden" id="set-hd-points"' in js  # 全局上限侧栏隐藏
    assert "pointsField('ed-points'" in js
    assert '请输入非负整数' in js and 'cd-field-err' in js
    # 非法不提交：设置/编辑/新增三处保存前校验
    assert js.count("validateNonNeg($('#set-hd-points'))") == 1
    assert js.count("validateNonNeg($('#ed-points'))") == 2
    assert r"/^\d+$/.test(v)" in js


def test_edit_disk_chip_quality_segmented():
    # 网盘 chip 多选保留 data-disk checkbox 语义
    assert 'cd-disk-chip' in js and 'data-disk="' in js
    assert "root.querySelectorAll('[data-disk]:checked')" in js
    assert '.cd-disk-chip:has(input:checked)' in css
    # 画质 segmented + 隐藏 select 保留 #ed-quality 值语义
    assert 'cd-segmented' in js and 'data-quality="' in js
    assert '<select id="ed-quality" class="cd-visually-hidden"' in js
    assert "quality: $('#ed-quality').value" in js  # 保存读值不变
    assert "sel.value = btn.dataset.quality" in js
    # 检查间隔保留 select，优雅样式
    assert '<select class="cd-select" id="ed-interval">' in js
    assert 'select.cd-select' in css and 'appearance:none' in css


def test_payload_unchanged():
    for k in ('token:', 'enabled:', 'hdhaven_enabled:', 'pansou_enabled:',
              'juying_enabled:', 'offline_enabled:', 'complete_auto_stop:',
              'hdhaven_token:',
              'clear_hdhaven_token:'):
        assert k in js
    # 全局上限只在工具箱编辑，侧栏不能用隐藏值覆盖新配置。
    assert 'hdhaven_global_max_points:' not in js
    for k in ('season:', 'disks:', 'quality:', 'interval:', 'sharer:',
              'keywords:', 'points:'):
        assert k in js


def test_node_check():
    node = shutil.which('node')
    if not node:
        return
    r = subprocess.run([node, '--check', str(root / 'page.js')],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
