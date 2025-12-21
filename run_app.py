"""
資產管理系統啟動腳本
用於 PyInstaller 打包後啟動 Streamlit 應用
"""
import subprocess
import sys
import os
import webbrowser
import time
import threading
import socket


def find_free_port():
    """找到一個可用的端口"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return s.getsockname()[1]


def get_app_path():
    """取得應用程式路徑"""
    if getattr(sys, 'frozen', False):
        # 打包後的執行檔 - 資料檔案在 _internal 資料夾中
        return os.path.join(os.path.dirname(sys.executable), '_internal')
    else:
        # 開發環境
        return os.path.dirname(os.path.abspath(__file__))


def open_browser(port):
    """延遲開啟瀏覽器"""
    time.sleep(2)  # 等待 Streamlit 啟動
    webbrowser.open(f'http://localhost:{port}')


def main():
    app_path = get_app_path()
    streamlit_script = os.path.join(app_path, 'streamlit_dashboard.py')

    # 確認主程式存在
    if not os.path.exists(streamlit_script):
        print(f"錯誤：找不到 {streamlit_script}")
        input("按 Enter 鍵結束...")
        sys.exit(1)

    # 設定工作目錄
    os.chdir(app_path)

    # 找到可用端口
    port = find_free_port()

    print("=" * 50)
    print("       資產管理系統")
    print("=" * 50)
    print(f"正在啟動應用程式...")
    print(f"網址：http://localhost:{port}")
    print("關閉此視窗即可結束程式")
    print("=" * 50)

    # 在背景開啟瀏覽器
    browser_thread = threading.Thread(target=open_browser, args=(port,))
    browser_thread.daemon = True
    browser_thread.start()

    # 啟動 Streamlit
    try:
        subprocess.run([
            sys.executable, '-m', 'streamlit', 'run',
            streamlit_script,
            f'--server.port={port}',
            '--server.headless=true',
            '--browser.gatherUsageStats=false',
            '--server.fileWatcherType=none',
            '--global.developmentMode=false'
        ])
    except KeyboardInterrupt:
        print("\n程式已結束")
    except Exception as e:
        print(f"錯誤：{e}")
        input("按 Enter 鍵結束...")


if __name__ == '__main__':
    main()
