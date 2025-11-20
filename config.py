# config.py
# 這是您的 API 金鑰設定檔

# 1. Capital API (Massive)
MASSIVE_API_KEY = "2FtPmYpzzRxf6V_wMtQmx7kv73s7nh8Y"

# 2. Daily / Hourly API (TradeStation)
# 注意：這個 Bearer Token 會過期！
# 在生產環境中，您需要一個 Refresh Token 流程來自動獲取新 Token。
# 但在目前測試中，請手動貼上您最新的 Token (包含 "Bearer " 前綴)。
# 1. 這是您的 Token "值" (方便您修改)
TRADESTATION_TOKEN_VALUE ="eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6Ik56WXpOekExUXpORVJFTXpNMFZHTkVSRVFqSTBSakV4TmpZek56aEdRVFJETmtJd1JVVXpNUSJ9.eyJodHRwOi8vdHJhZGVzdGF0aW9uLmNvbS9pZ25vcmVfZHVhbF9sb2dvbiI6ImZhbHNlIiwiaHR0cDovL3RyYWRlc3RhdGlvbi5jb20vY2xpZW50X3RhZyI6IlFxZnY3IiwiaHR0cDovL3RyYWRlc3RhdGlvbi5jb20vdXNlcm5hbWUiOiJNb21lbnR1bUZpbkRlbW8iLCJodHRwOi8vdHJhZGVzdGF0aW9uLmNvbS9mZGNuX2lkIjoiNTA2NTUzOCIsImh0dHA6Ly90cmFkZXN0YXRpb24uY29tL29ueXhfaWQiOjk0MTExMywiaHR0cDovL3RyYWRlc3RhdGlvbi5jb20vdGVtcF9jcmVkZW50aWFscyI6ZmFsc2UsImlzcyI6Imh0dHBzOi8vc2lnbmluLnRyYWRlc3RhdGlvbi5jb20vIiwic3ViIjoiYXV0aDB8NTA2NTUzOCIsImF1ZCI6WyJodHRwczovL2FwaS50cmFkZXN0YXRpb24uY29tIiwiaHR0cHM6Ly90cmFkZXN0YXRpb24tcHJvZC50c2xvZ2luLmF1dGgwLmNvbS91c2VyaW5mbyJdLCJpYXQiOjE3NjM2MjU3OTMsImV4cCI6MTc2MzYyNjk5Mywic2NvcGUiOiJvcGVuaWQgcHJvZmlsZSBNYXJrZXREYXRhIFJlYWRBY2NvdW50IFRyYWRlIE1hdHJpeCBPcHRpb25TcHJlYWRzIG9mZmxpbmVfYWNjZXNzIiwiYXpwIjoiaVBBQUJFdm0xRHcxOVN2NnY2YnpzdXVjTWQ4UlY0Rk4ifQ.eHcBfG-KzTSp66XH-IW07UW1_F1k6OJxaztQsyNFmXrpT1RXWrZMrWw6tQ_-AOH6KccQM19as00l9HcMc53PB9yXSrREDRxMdzQfk76ZaO4I2LklSlHxsXVaQraE_F8LXSOlnT7p3bLRpJONqJAz4M_l0r8BDttgjLWJcgYt51i7RHb7200UES8Dxzbl3lNnPbM6PkkuUV3HP0OosjsyR4Z69EMhYlcSoNNjaW8ogtQ-GyD01h84CWTNDMS0SLgsLdFQmV6Xd-6FNTibaIv_oh17sWXWrOkHr4nXwkfkMtaSROoGoawCPJfQhj325ofwamdZFu64OJ4vxiqorYEx4Q"

# 2. 這是最終傳輸時的標頭格式 (自動將前綴和值組合)
TRADESTATION_TOKEN = f"Bearer {TRADESTATION_TOKEN_VALUE}"

# 3. TradeStation 帳戶設定
# (*** 新增 ***)
TRADESTATION_ACCOUNT_ID = "SIM935145F"

# 4. OAuth 設定
TS_CLIENT_ID = "iPAABEvm1Dw19Sv6v6bzsuucMd8RV4FN"
TS_CLIENT_SECRET = "lFn69tY5Rhx8stLiskNKIr_E5NYWsK863LEH7YBEwbuyXvzhv02xIdtu_tFDyPDY"
# 這是您在 TradeStation 開發者後台設定的 "Redirect URI"
# 根據您的 payload，您設定的是 http://localhost:8080
# 建議：為了讓 Flask 方便接收，請確保您的 Flask 也是跑在 8080 port，
# 或者去 TradeStation 後台把 Redirect URI 改成 http://localhost:5000/api/callback
TS_REDIRECT_URI = "http://localhost:8080/api/callback" 
TS_API_BASE_URL = "https://api.tradestation.com/v3"
TS_SIGNIN_URL = "https://signin.tradestation.com/oauth/token"
TS_AUTHORIZE_URL = "https://signin.tradestation.com/authorize"