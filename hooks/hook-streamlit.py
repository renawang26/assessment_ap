"""
PyInstaller hook for Streamlit
確保 Streamlit 的所有必要檔案都被打包
"""
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

# 收集 Streamlit 資料檔案（包含靜態檔案、模板等）
datas = collect_data_files('streamlit')
datas += copy_metadata('streamlit')

# 收集所有子模組
hiddenimports = collect_submodules('streamlit')

# 額外需要的模組
hiddenimports += [
    'streamlit.web',
    'streamlit.web.cli',
    'streamlit.web.server',
    'streamlit.runtime',
    'streamlit.runtime.scriptrunner',
    'streamlit.runtime.caching',
    'streamlit.components',
    'validators',
    'toml',
    'tornado',
    'watchdog',
    'click',
    'rich',
    'packaging',
    'altair',
    'pydeck',
]
