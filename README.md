# PyroTimecode Server v0.1

Server điều phối độc lập cho:

- Tracyy/PyroTimecode Master tại FOH;
- PyroTimecode Node tại điểm xa;
- browser chỉ hiển thị đồng hồ timecode.

Server **không phát từng frame**, **không stream LTC** và **không có lệnh kích pháo**. Node phải tạo LTC/MTC tại chỗ bằng local clock đã được đồng bộ.

## Chức năng hiện có

- WebSocket riêng cho Master, Node và Viewer;
- token riêng theo vai trò;
- `run_id` và sequence chống packet cũ/trùng;
- state machine: PREPARED → ARMED → PREROLL → RUNNING;
- kiểm tra required Node phải READY trước khi ARM;
- chuyển `T0`, FPS, Offset, Pre-roll và Duration;
- heartbeat, clock anchor, Pause/Resume/Stop/Finished;
- audit log SQLite;
- trang web thử chỉ hiển thị `HH:MM:SS:FF`;
- Docker và systemd mẫu.

## Chạy nhanh bằng Docker

```bash
cp .env.example .env
```

Đổi toàn bộ token trong `.env` thành chuỗi ngẫu nhiên dài. Sau đó:

```bash
docker compose up -d --build
```

Kiểm tra:

```bash
curl http://127.0.0.1:8091/health
```

Trang đồng hồ:

```text
http://SERVER_IP:8091/show/SHOW-001
```

Nhập `VIEWER_TOKEN` khi trang yêu cầu.

## Chạy trực tiếp bằng Python

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
set -a
source .env
set +a
uvicorn app.main:app --host 0.0.0.0 --port 8091 --workers 1
```

Windows PowerShell cần đặt biến môi trường bằng `$env:MASTER_TOKEN=...` hoặc dùng Docker.

## Reverse proxy HTTPS

Đặt server sau Caddy hoặc Nginx:

```text
https://timecode.example.com
wss://timecode.example.com/ws/...
```

WebSocket qua Internet phải dùng TLS. Không mở trực tiếp Uvicorn ra Internet nếu chưa có firewall và HTTPS reverse proxy.

## Giới hạn v0.1

- Active session giữ trong RAM và chỉ hỗ trợ **một Uvicorn worker**.
- SQLite chỉ lưu audit log, không tự khôi phục một show đang chạy sau restart.
- Sau khi server restart, Master và Node phải Prepare/ARM lại.
- Node vẫn phải tự đồng bộ local clock bằng GNSS/PTP/NTP phù hợp; server không thể biến 5G công cộng thành clock realtime.
- Chưa có Redis/cluster/failover server.

Việc không tự khôi phục một phiên ARMED/RUNNING sau restart là chủ đích an toàn để tránh lịch cũ tự hoạt động lại.

## Test

```bash
python -m unittest discover -s tests -v
```

## Admin API

Header:

```text
X-Admin-Token: ADMIN_TOKEN
```

Endpoints:

```text
GET /api/admin/sessions
GET /api/admin/audit/{show_id}?limit=100
```

## Bước tiếp theo

Phần tiếp theo cần viết hai client native:

1. `PyroTimecode Master Client` tích hợp vào Tracyy;
2. `PyroTimecode Remote Node` nhận schedule, chạy local clock và phát LTC/MTC.

## Deploy nhanh lên Railway

Bản này đã có:

- `Dockerfile` đọc biến `PORT` do Railway cấp;
- `railway.json` dùng Dockerfile, healthcheck `/health` và restart khi lỗi;
- `.env.railway.example`;
- hướng dẫn tiếng Việt trong `RAILWAY_DEPLOY_VI.md`;
- script tạo token trong `tools/generate_tokens.py`.

Điểm quan trọng:

```text
Volume mount: /app/data
DATABASE_PATH=/app/data/pyrotimecode.sqlite3
1 replica
1 Uvicorn worker
```

Không deploy hoặc restart Railway trong khi show đang ARMED/RUNNING.
