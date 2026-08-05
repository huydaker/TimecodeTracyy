# Deploy PyroTimecode Server lên Railway

## 1. Đưa source lên GitHub

Tạo repository mới, sau đó đưa toàn bộ nội dung thư mục này lên **gốc repository**. Các file cần nằm ở gốc:

```text
Dockerfile
railway.json
requirements.txt
app/
```

Không đưa file `.env` hoặc token thật lên GitHub.

## 2. Tạo project Railway

1. Đăng nhập Railway bằng GitHub.
2. Chọn **New Project**.
3. Chọn **Deploy from GitHub repo**.
4. Chọn repository PyroTimecode.
5. Railway sẽ tự nhận `Dockerfile` và `railway.json`.

## 3. Tạo token

Trên Mac hoặc máy cá nhân:

```bash
python3 tools/generate_tokens.py
```

Sao chép bốn dòng kết quả. Không đăng hoặc gửi các token này công khai.

## 4. Đặt Variables trên Railway

Mở service → **Variables** → **RAW Editor**, nhập:

```env
MASTER_TOKEN=TOKEN_MASTER_CUA_BAN
NODE_TOKEN=TOKEN_NODE_CUA_BAN
VIEWER_TOKEN=TOKEN_VIEWER_CUA_BAN
ADMIN_TOKEN=TOKEN_ADMIN_CUA_BAN
DATABASE_PATH=/app/data/pyrotimecode.sqlite3
AUTH_TIMEOUT_SECONDS=10
HEARTBEAT_TIMEOUT_SECONDS=5
ALLOWED_ORIGINS=*
```

Không cần tự đặt `HOST` hoặc `PORT`. Railway tự cấp `PORT`, còn server luôn bind `0.0.0.0`.

Sau khi có domain Railway, nên đổi `ALLOWED_ORIGINS=*` thành domain chính xác, ví dụ:

```env
ALLOWED_ORIGINS=https://pyrotimecode-production.up.railway.app
```

## 5. Gắn Volume cho SQLite

Mở project canvas:

1. Chọn **New Volume**.
2. Gắn volume vào service PyroTimecode.
3. Đặt mount path:

```text
/app/data
```

Nếu bỏ bước này, audit log SQLite có thể mất sau khi redeploy/restart.

## 6. Tạo public domain

Service → **Settings** → **Networking** → **Generate Domain**.

Ví dụ Railway cấp:

```text
https://pyrotimecode-production.up.railway.app
```

Railway tự cấp HTTPS. WebSocket dùng `wss://` trên cùng domain.

## 7. Kiểm tra

Health endpoint:

```text
https://DOMAIN_RAILWAY/health
```

Trang đồng hồ:

```text
https://DOMAIN_RAILWAY/show/SHOW-001
```

Nhập `VIEWER_TOKEN` để kết nối.

WebSocket endpoints:

```text
Master: wss://DOMAIN_RAILWAY/ws/master/SHOW-001
Node:   wss://DOMAIN_RAILWAY/ws/node/SHOW-001/NODE-01
Viewer: wss://DOMAIN_RAILWAY/ws/view/SHOW-001
```

## 8. Cấu hình bắt buộc cho v0.2

- Chỉ dùng **1 service instance / 1 replica**.
- Chỉ chạy **1 Uvicorn worker**.
- Không bật autoscaling hoặc multi-region.
- Không deploy/restart trong khi show đang ARMED hoặc RUNNING.
- Active WebSocket session vẫn nằm trong RAM; khi service restart, Master và Node phải Prepare/ARM lại.
- Railway chỉ chuyển lịch và trạng thái. Remote Node phải chạy clock cục bộ và tạo LTC/MTC tại điểm bắn.

## 9. Log

Railway service → **Deployments** hoặc **Logs**.

Log khởi động đúng thường có:

```text
Uvicorn running on http://0.0.0.0:<PORT>
Application startup complete
```

## 10. Lỗi thường gặp

### Application failed to respond

Kiểm tra Dockerfile còn dùng:

```text
--host 0.0.0.0 --port ${PORT:-8091}
```

### Missing required environment variable

Thiếu một trong bốn token:

```text
MASTER_TOKEN
NODE_TOKEN
VIEWER_TOKEN
ADMIN_TOKEN
```

### Database is readonly hoặc audit log mất

Kiểm tra volume đã mount đúng:

```text
/app/data
```

và:

```env
DATABASE_PATH=/app/data/pyrotimecode.sqlite3
```

### Viewer không kết nối

- Mở đúng `/show/SHOW-001`.
- Nhập đúng `VIEWER_TOKEN`.
- Browser phải kết nối `wss://`, không phải `ws://`, khi trang dùng HTTPS.
