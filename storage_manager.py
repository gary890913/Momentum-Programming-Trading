# storage_manager.py
import os
import json
from google.cloud import storage

# --- 設定 ---
# 當環境變數中有 'GAE_ENV' (App Engine 預設會有) 或 'USE_GCS' 時，啟用 GCS 模式
USE_GCS = os.environ.get('GAE_ENV') or os.environ.get('USE_GCS') == 'True'

# 您的儲存桶名稱
BUCKET_NAME = "momentum-trading-storage"

# 初始化 GCS Client (只在 GCS 模式下初始化，避免本地沒憑證報錯)
storage_client = None
bucket = None

if USE_GCS:
    try:
        storage_client = storage.Client()
        bucket = storage_client.bucket(BUCKET_NAME)
        print(f"=== Storage Manager: 已啟用 GCS 模式 (Bucket: {BUCKET_NAME}) ===")
    except Exception as e:
        print(f"!!! GCS 初始化失敗: {e}，將降級回本地模式。")
        USE_GCS = False

# ---------------------------------------------------------
# JSON 讀寫 (用於 cache, token, watchlist)
# ---------------------------------------------------------

def save_json(file_path, data):
    """儲存 JSON 資料"""
    if USE_GCS:
        # GCS 模式：路徑不需要 'cache/' 前綴，或者您可以保留作為資料夾結構
        # 這裡我們將 Windows 風格路徑符號轉為雲端通用的 '/'
        blob_name = file_path.replace('\\', '/')
        blob = bucket.blob(blob_name)
        blob.upload_from_string(
            json.dumps(data, ensure_ascii=False, indent=4),
            content_type='application/json'
        )
        print(f"[GCS] 已儲存: {blob_name}")
    else:
        # 本地模式 (保留原本方式)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        print(f"[Local] 已儲存: {file_path}")

def load_json(file_path, default=None):
    """讀取 JSON 資料"""
    if default is None:
        default = {}

    if USE_GCS:
        blob_name = file_path.replace('\\', '/')
        blob = bucket.blob(blob_name)
        if blob.exists():
            try:
                data_str = blob.download_as_text(encoding='utf-8')
                return json.loads(data_str)
            except Exception as e:
                print(f"[GCS] 讀取錯誤 {blob_name}: {e}")
                return default
        else:
            return default
    else:
        # 本地模式
        if os.path.exists(file_path):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except:
                return default
        else:
            return default

# ---------------------------------------------------------
# 文字檔 附加寫入 (用於 orders.txt)
# ---------------------------------------------------------

def append_text(file_path, text_content):
    """
    附加文字到檔案
    注意：GCS 不支援直接 append，必須先讀取再寫入 (適合小量 Log)
    """
    if USE_GCS:
        blob_name = file_path.replace('\\', '/')
        blob = bucket.blob(blob_name)
        
        current_content = ""
        if blob.exists():
            current_content = blob.download_as_text(encoding='utf-8')
        
        new_content = current_content + text_content
        blob.upload_from_string(new_content, content_type='text/plain')
        print(f"[GCS] 已附加文字到: {blob_name}")
    else:
        # 本地模式
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, 'a', encoding='utf-8') as f:
            f.write(text_content)
        print(f"[Local] 已附加文字到: {file_path}")