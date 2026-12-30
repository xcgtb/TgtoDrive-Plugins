"""测试隔离护栏：防 /tmp/settings.json 跨测试污染。

_settings_path(context) = data_dir.parent/settings.json；个别测试
data_dir 直接落在 /tmp/tmpXXXX 时，保存设置会写出 /tmp/settings.json
（enabled:false），后续读 settings 的测试被连锁假失败污染。
每测前把预存的 /tmp/settings.json 移开，跑完删掉本测生成的，
再恢复预存文件（无预存则保持不存在）。
"""
import os
import tempfile
from pathlib import Path

import pytest

_SETTINGS = Path(tempfile.gettempdir()) / 'settings.json'


@pytest.fixture(autouse=True)
def _isolate_tmp_settings():
    backup = None
    if _SETTINGS.exists():
        fd, name = tempfile.mkstemp(prefix='settings.json.pytest-',
                                    dir=str(_SETTINGS.parent))
        os.close(fd)
        backup = Path(name)
        os.replace(_SETTINGS, backup)
    try:
        yield
    finally:
        try:
            _SETTINGS.unlink()
        except FileNotFoundError:
            pass
        if backup is not None:
            os.replace(backup, _SETTINGS)
