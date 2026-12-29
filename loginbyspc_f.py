import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Thread
from urllib.parse import quote, urlparse

import requests
from flask import Flask, jsonify, render_template_string, request

LOGIN_URL = "https://shopee.vn/api/v4/account/login_by_password"
LOGIN_REFERRER = (
    "https://shopee.vn/buyer/login?from=https%3A%2F%2Fshopee.vn%2Fuser%2Fpurchase%2Forder%2F251945157249984%3Ftype%3D6"
    "&next=https%3A%2F%2Fshopee.vn%2Fuser%2Fpurchase%2Forder%2F251945157249984%3Ftype%3D6"
)

DEVICE_FINGERPRINT = (
    "uizfRHvbmra+27SLBG8x1w==|"
    "WsxPgzKx+NnJeKBbB2Qe8o92CCxDtsiW55ObadawJfWi48fWNhRm4SXcugzCPbcVuf9S3pngCONcnA==|"
    "FAF8D8FoExLVvTIq|08|3"
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
)

BASE_HEADERS = {
    "accept": "application/json",
    "accept-language": "en-US,en;q=0.9",
    "af-ac-enc-dat": "8466fa97a148afe5",
    "af-ac-enc-sz-token": DEVICE_FINGERPRINT,
    "content-type": "application/json",
    "origin": "https://shopee.vn",
    "priority": "u=1, i",
    "referer": LOGIN_REFERRER,
    "sec-ch-ua": '"Microsoft Edge";v="159", "Not/A)Brand";v="8", "Chromium";v="159"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "user-agent": USER_AGENT,
    "x-api-source": "pc",
    "x-csrftoken": "lWNR1WkhC9Mls4u2adkpycGsA4zJiE3R",
    "x-requested-with": "XMLHttpRequest",
    "x-sap-ri": "d18b336b68f7ee7f467854372a017778531dcc3e50a2ccd2ed74",
    "x-sap-sec": (
        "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"
    ),
    "x-shopee-language": "en",
    "x-sz-sdk-version": "1.12.47",
}

BASE_COOKIES = [
    ("language", "en", ".shopee.vn"),
    ("ssr-tz", "Asia/Bangkok", "shopee.vn"),
    ("_gcl_au", "1.1.1902377095.1797332090", ".shopee.vn"),
    ("REC_T_ID", "f3ae7a70-f875-11f1-83b0-52ad66a6536f", ".shopee.vn"),
    ("_QPWSDCXHZQA", "d01dad20-a0da-46ef-9b2c-b7458a8c4fbd", "shopee.vn"),
    ("REC7iLP4Q", "26b00455-20c7-472a-9a5f-838532c6a4b9", ".shopee.vn"),
    ("_ga", "GA1.1.73793865.1797332093", ".shopee.vn"),
    ("_fbp", "fb.1.1797332093371.842123506825410636", ".shopee.vn"),
    ("_twpid", "tw.1797432011029.317122325750886920", ".shopee.vn"),
    ("SPC_CLIENTID", "SXUwYW9WbEhZVVh3mrxlcseivgkchbro", ".shopee.vn"),
    (
        "_hjSessionUser_868286",
        "eyJpZCI6IjlmYzRmNGI2LWVkZGMtNWY5My1hMDg4LTI5YmViNjEwOTRjYiIsImNyZWF0ZWQiOjE3OTczMzIwOTM0MjksImV4aXN0aW5nIjp0cnVlfQ==",
        ".shopee.vn",
    ),
    ("_med", "affiliates", ".shopee.vn"),
    ("SPC_EC", "-", ".shopee.vn"),
    ("_sapid", "18ffb8ef61e399841da274edd0e55a22fbe6f071b9c4de9832121691", "shopee.vn"),
    ("csrftoken", "lWNR1WkhC9Mls4u2adkpycGsA4zJiE3R", ".shopee.vn"),
    ("SPC_SI", "RTsyawAAAABtR0Nyb3NDdfiJBwAAAAAAdDVxVWtxcUY=", ".shopee.vn"),
    (
        "SPC_SEC_SI",
        "v1-YW9kTXA0OTlYSktsOEZjOW+CcA0+Et2sR0WHsIelsd+n+UFLWmcuay9kXbswDXVmMqa7UvKuwukcjsqApxLjWlzN+vOeqZSrBM+bk0udykE=",
        "shopee.vn",
    ),
    (
        "_hjSession_868286",
        "eyJpZCI6IjJmZjBiZDJmLTk4ZjctNDAyOC1hMWU0LTlmZTQyODVjMjlhNCIsImMiOjE3OTg1NDAyMTIyMzIsInMiOjAsInIiOjAsInNiIjowLCJzciI6MCwic2UiOjAsImZzIjowLCJzcCI6MX0=",
        ".shopee.vn",
    ),
    ("SPC_CDS_CHAT", "c8739e0a-eb32-4bed-909e-1a5a1c343493", ".shopee.vn"),
    ("SPC_R_T_IV", "YnFiM3h5eGVjb2t3RmloMA==", ".shopee.vn"),
    (
        "SPC_T_ID",
        "OH+w6tKYQmyETX+zqaeUggOeNgpPBIRMSdlum+6/4VTO7MecPfuF1TYWY8fTuQDIK1Yx5xmjUwl42/oelc7wPd3TvuU+fm4z+vOIYqV70qoppc1/fwBxK7/iBS9AWHu9OeHVestK39/FIqFd0JEbZvf/3mRg5Skvu0+SdFINWvs=",
        ".shopee.vn",
    ),
    ("SPC_T_IV", "YnFiM3h5eGVjb2t3RmloMA==", ".shopee.vn"),
    (
        "SPC_R_T_ID",
        "OH+w6tKYQmyETX+zqaeUggOeNgpPBIRMSdlum+6/4VTO7MecPfuF1TYWY8fTuQDIK1Yx5xmjUwl42/oelc7wPd3TvuU+fm4z+vOIYqV70qoppc1/fwBxK7/iBS9AWHu9OeHVestK39/FIqFd0JEbZvf/3mRg5Skvu0+SdFINWvs=",
        ".shopee.vn",
    ),
    ("sense_sa_r", "s", ".shopee.vn"),
    (
        "shopee_webUnique_ccd",
        "uizfRHvbmra%2B27SLBG8x1w%3D%3D%7CWsxPgzKx%2BNnJeKBbB2Qe8o92CCxDtsiW55ObadawJfWi48fWNhRm4SXcugzCPbcVuf9S3pngCONcnA%3D%3D%7CFAF8D8FoExLVvTIq%7C08%7C3",
        "shopee.vn",
    ),
    ("ds", "4235203c4528888045a8de36016a5088", "shopee.vn"),
    ("_ga_4GPP1ZXG63", "GS2.1.s1798540211$o13$g1$t1798540237$j34$l0$h1632218611", ".shopee.vn"),
    ("_twsid", "1798540210194-709070463.11.1798540244469", ".shopee.vn"),
]


def clean_spc_f(value):
    """Chuẩn hóa giá trị SPC_F (hỗ trợ cả dạng SPC_F=xxx hoặc xxx)."""
    raw = str(value or "").strip()
    if raw.upper().startswith("SPC_F="):
        raw = raw.split("=", 1)[1].strip()
    return raw.rstrip(";")


def hash_shopee_password(password):
    """Mã hóa mật khẩu theo chuẩn Shopee: SHA-256(MD5 hex)."""
    md5_hex = hashlib.md5(password.encode("utf-8")).hexdigest()
    return hashlib.sha256(md5_hex.encode("utf-8")).hexdigest()


def build_proxy_url(proxy_str):
    """Chuyển chuỗi proxy (ip:port, ip:port:user:pass, scheme://...) sang URL cho requests."""
    if not proxy_str:
        return None
    raw = str(proxy_str).strip()
    if not raw:
        return None
    if "://" not in raw and raw.count(":") == 3 and "@" not in raw:
        host, port, user, pwd = raw.split(":", 3)
        return f"http://{quote(user.strip())}:{quote(pwd.strip())}@{host.strip()}:{port.strip()}"
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlparse(raw)
    if not parsed.hostname or not parsed.port:
        raise ValueError(f"Proxy không hợp lệ: {proxy_str}")
    if parsed.username is not None:
        return (
            f"{parsed.scheme}://{quote(parsed.username)}:{quote(parsed.password or '')}"
            f"@{parsed.hostname}:{parsed.port}"
        )
    return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"


def build_login_payload(account, password, already_hashed=False):
    """Tạo payload JSON cho API login_by_password."""
    password_hash = password if already_hashed else hash_shopee_password(password)
    account_field = "email" if "@" in account else "username"
    return {
        account_field: account,
        "password": password_hash,
        "support_ivs": True,
        "stay_logged_in": True,
        "client_identifier": {
            "security_device_fingerprint": DEVICE_FINGERPRINT,
        },
    }


def login_by_spc_f(username, password, spc_f, already_hashed=False, proxy=None, timeout=20):
    """Gửi request login_by_password thuần HTTP kèm cookie SPC_F (không mở trình duyệt)."""
    spc_f_val = clean_spc_f(spc_f)
    if not username or not password or not spc_f_val:
        raise ValueError("Thiếu tài khoản, mật khẩu hoặc SPC_F.")

    session = requests.Session()
    for name, val, domain in BASE_COOKIES:
        session.cookies.set(name, val, domain=domain, path="/")
    session.cookies.set("SPC_F", spc_f_val, domain=".shopee.vn", path="/")

    proxies = None
    proxy_url = build_proxy_url(proxy)
    if proxy_url:
        proxies = {"http": proxy_url, "https": proxy_url}

    payload = build_login_payload(username, password, already_hashed=already_hashed)
    resp = session.post(
        LOGIN_URL,
        headers=BASE_HEADERS,
        json=payload,
        proxies=proxies,
        timeout=timeout,
    )

    try:
        data = resp.json()
    except Exception:
        data = {"raw_text": resp.text}

    cookies = session.cookies.get_dict()
    return {
        "status": resp.status_code,
        "data": data,
        "spc_st": cookies.get("SPC_ST"),
        "spc_f": cookies.get("SPC_F") or spc_f_val,
        "spc_ec": cookies.get("SPC_EC"),
    }


def _summarize_result(res):
    """Tạo trạng thái & thông báo ngắn gọn từ kết quả login_by_spc_f."""
    if res.get("spc_st"):
        return "done", "Đăng nhập thành công"
    data = res.get("data")
    if isinstance(data, dict):
        err_msg = data.get("error_msg")
        err_code = data.get("error")
        if err_msg:
            return "error", err_msg
        if err_code == 2:
            return "error", "Sai mật khẩu (error=2)"
        if err_code == 98:
            return "error", "Cần xác minh IVS (error=98)"
        if err_code not in (None, 0):
            return "error", f"Shopee error={err_code}"
        if err_code == 0:
            inner = data.get("data") if isinstance(data.get("data"), dict) else {}
            uid = inner.get("userid")
            return "error", f"error=0 nhưng chưa có SPC_ST (userid={uid})"
    return "error", f"HTTP {res.get('status')} - Chưa lấy được SPC_ST"


# ============================================================
# WEB DASHBOARD (FLASK)
# ============================================================
app = Flask(__name__)
jobs_lock = Lock()
jobs_store = []
job_counter = 0
stop_event = Event()

DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Shopee Login by SPC_F (HTTP)</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
      background: #0b0d17;
      color: #e5e7eb;
      min-height: 100vh;
      padding: 28px 18px;
    }
    .container { max-width: 1120px; margin: 0 auto; }
    h1 {
      font-size: 26px; font-weight: 800; text-align: center; margin-bottom: 6px;
      background: linear-gradient(135deg, #ee4e2e, #ff7a45);
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }
    .sub { text-align: center; color: #9ca3af; font-size: 13px; margin-bottom: 22px; }
    .card {
      background: rgba(255,255,255,0.04);
      border: 1px solid rgba(255,255,255,0.09);
      border-radius: 14px; padding: 20px; margin-bottom: 18px;
    }
    .tabs { display: flex; gap: 8px; margin-bottom: 14px; }
    .tab-btn {
      padding: 8px 14px; border-radius: 8px; border: 1px solid rgba(255,255,255,0.12);
      background: transparent; color: #9ca3af; cursor: pointer; font-weight: 600; font-size: 13px;
    }
    .tab-btn.active { background: #ee4e2e; color: #fff; border-color: #ee4e2e; }
    .hidden { display: none; }
    label { display: block; font-size: 12px; color: #9ca3af; margin-bottom: 6px; font-weight: 600; }
    input[type="text"], input[type="number"], textarea {
      width: 100%; padding: 10px 12px; border-radius: 9px;
      border: 1px solid rgba(255,255,255,0.12); background: rgba(0,0,0,0.35);
      color: #f3f4f6; font-size: 13px; outline: none;
    }
    textarea { min-height: 140px; font-family: monospace; resize: vertical; }
    input:focus, textarea:focus { border-color: #ee4e2e; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .row-actions {
      display: flex; flex-wrap: wrap; gap: 12px; align-items: center;
      justify-content: space-between; margin-top: 14px;
    }
    .checkbox-wrap { display: flex; align-items: center; gap: 8px; font-size: 13px; cursor: pointer; }
    .btn {
      padding: 10px 18px; border: none; border-radius: 9px; font-weight: 700;
      font-size: 13px; cursor: pointer; transition: 0.15s;
    }
    .btn:hover { opacity: 0.9; }
    .btn-primary { background: linear-gradient(135deg, #ee4e2e, #ff6b35); color: #fff; }
    .btn-secondary { background: rgba(255,255,255,0.08); color: #e5e7eb; }
    .btn-danger { background: rgba(239,68,68,0.22); color: #fca5a5; border: 1px solid rgba(239,68,68,0.4); }
    .stats { display: flex; gap: 14px; flex-wrap: wrap; font-size: 13px; color: #9ca3af; margin-bottom: 12px; }
    .stats b { color: #f9fafb; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid rgba(255,255,255,0.07); vertical-align: top; }
    th { color: #9ca3af; font-weight: 600; font-size: 12px; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
    .badge-queued { background: rgba(148,163,184,0.18); color: #cbd5e1; }
    .badge-running { background: rgba(59,130,246,0.2); color: #93c5fd; }
    .badge-done { background: rgba(34,197,94,0.2); color: #86efac; }
    .badge-error { background: rgba(239,68,68,0.2); color: #fca5a5; }
    .badge-stopped { background: rgba(245,158,11,0.2); color: #fcd34d; }
    .mono { font-family: monospace; font-size: 12px; word-break: break-all; }
    .mini-btn {
      padding: 4px 8px; border-radius: 6px; border: 1px solid rgba(255,255,255,0.14);
      background: rgba(255,255,255,0.06); color: #e5e7eb; font-size: 11px; cursor: pointer;
    }
    pre {
      margin-top: 8px; padding: 10px; border-radius: 8px; background: rgba(0,0,0,0.45);
      max-height: 220px; overflow: auto; font-size: 11px; color: #cbd5e1;
    }
    @media (max-width: 720px) { .grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="container">
    <h1>Shopee Login by SPC_F</h1>
    <div class="sub">Chạy thuần HTTP Requests (không mở Chrome), hỗ trợ đa luồng & Proxy</div>

    <div class="card">
      <div class="tabs">
        <button class="tab-btn active" id="tabSingleBtn" onclick="switchTab('single')">1 Tài khoản</button>
        <button class="tab-btn" id="tabBatchBtn" onclick="switchTab('batch')">Nhiều tài khoản</button>
      </div>

      <div id="singlePane">
        <div class="grid">
          <div>
            <label>Tài khoản (<code>tk|mk|spc_f</code> hoặc <code>tk|mk|SPC_F=xxx</code>)</label>
            <input id="singleCombo" type="text" placeholder="wxw36v3uwa|3A!3UhV86t|SPC_F=yuB29D7wYSZ5r70KPwwxe0MSk0bP2K8q" />
          </div>
          <div>
            <label>Proxy HTTP (tùy chọn: <code>ip:port:user:pass</code>)</label>
            <input id="singleProxy" type="text" placeholder="1.2.3.4:8080:user:pass" />
          </div>
        </div>
      </div>

      <div id="batchPane" class="hidden">
        <div class="grid">
          <div>
            <label>Danh sách tài khoản (mỗi dòng: <code>tk|mk|spc_f</code>)</label>
            <textarea id="batchLines" placeholder="wxw36v3uwa|3A!3UhV86t|SPC_F=yuB29D7wYSZ5r70KPwwxe0MSk0bP2K8q"></textarea>
          </div>
          <div>
            <label>Danh sách Proxy HTTP (mỗi dòng 1 proxy, tự xoay vòng theo TK)</label>
            <textarea id="batchProxies" placeholder="1.2.3.4:8080:user:pass&#10;http://user:pass@1.2.3.4:8080&#10;1.2.3.4:8080"></textarea>
          </div>
        </div>
        <div style="margin-top:10px; max-width:220px;">
          <label>Số luồng chạy song song (1 - 50)</label>
          <input id="batchThreads" type="number" value="5" min="1" max="50" />
        </div>
      </div>

      <div class="row-actions">
        <label class="checkbox-wrap">
          <input type="checkbox" id="alreadyHashed" />
          Mật khẩu đã mã hóa SHA-256(MD5)
        </label>
        <div style="display:flex; gap:8px;">
          <button class="btn btn-danger" onclick="stopJobs()">Dừng</button>
          <button class="btn btn-secondary" onclick="clearFinished()">Xóa đã xong</button>
          <button class="btn btn-primary" onclick="startJobs()">Bắt đầu đăng nhập</button>
        </div>
      </div>

      <div class="row-actions" style="border-top:1px solid rgba(255,255,255,0.08); padding-top:12px;">
        <div style="display:flex; flex-wrap:wrap; gap:14px; align-items:center;">
          <span style="font-size:12px; color:#9ca3af; font-weight:600;">Lọc:</span>
          <label class="checkbox-wrap"><input type="checkbox" id="copyDone" checked /> Thành công</label>
          <label class="checkbox-wrap"><input type="checkbox" id="copyError" /> Thất bại</label>
          <span style="font-size:12px; color:#9ca3af; font-weight:600; margin-left:8px;">Trường copy:</span>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldTk" checked /> tk</label>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldMk" checked /> mk</label>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldSpcF" checked /> spc_f</label>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldSpcSt" checked /> spc_st</label>
        </div>
        <button class="btn btn-secondary" onclick="copyCustom()">Copy theo tùy chọn</button>
      </div>
    </div>

    <div class="card">
      <div class="stats" id="statsBar">Tổng: <b>0</b> | Đang xử lý: <b>0</b> | Có SPC_ST: <b>0</b> | Lỗi: <b>0</b></div>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Tài khoản</th>
            <th>Proxy</th>
            <th>Trạng thái</th>
            <th>SPC_ST / Kết quả</th>
            <th>Chi tiết</th>
          </tr>
        </thead>
        <tbody id="jobsBody"></tbody>
      </table>
    </div>
  </div>

  <script>
    let currentTab = 'single';
    let latestJobs = [];
    const expanded = new Set();

    function switchTab(tab) {
      currentTab = tab;
      document.getElementById('singlePane').classList.toggle('hidden', tab !== 'single');
      document.getElementById('batchPane').classList.toggle('hidden', tab !== 'batch');
      document.getElementById('tabSingleBtn').classList.toggle('active', tab === 'single');
      document.getElementById('tabBatchBtn').classList.toggle('active', tab === 'batch');
    }

    function parseAccountLine(line, fallbackProxy) {
      const parts = line.split('|').map(s => s.trim());
      if (parts.length < 3 || !parts[0] || !parts[1] || !parts[2]) return null;
      const username = parts[0];
      const password = parts[1];
      let spc_f = parts[2];
      if (spc_f.toUpperCase().startsWith('SPC_F=')) {
        spc_f = spc_f.slice(6).trim();
      }
      const proxy = (parts.length >= 4 && parts[3]) ? parts[3] : (fallbackProxy || null);
      return { username, password, spc_f, proxy };
    }

    async function startJobs() {
      const already_hashed = document.getElementById('alreadyHashed').checked;
      const threads = currentTab === 'batch'
        ? Math.max(1, Math.min(50, parseInt(document.getElementById('batchThreads').value || '5', 10)))
        : 1;
      const accounts = [];

      if (currentTab === 'single') {
        const comboRaw = document.getElementById('singleCombo').value.trim();
        const proxy = document.getElementById('singleProxy').value.trim();
        const parsed = parseAccountLine(comboRaw, proxy);
        if (!parsed) {
          return alert('Vui lòng nhập đúng định dạng tk|mk|spc_f (hoặc tk|mk|SPC_F=xxx).');
        }
        accounts.push(parsed);
      } else {
        const lines = document.getElementById('batchLines').value.split(/\\r?\\n/).map(s => s.trim()).filter(Boolean);
        const proxies = document.getElementById('batchProxies').value.split(/\\r?\\n/).map(s => s.trim()).filter(Boolean);
        lines.forEach((line, idx) => {
          const fallbackProxy = proxies.length ? proxies[idx % proxies.length] : null;
          const parsed = parseAccountLine(line, fallbackProxy);
          if (parsed) accounts.push(parsed);
        });
        if (!accounts.length) return alert('Không có dòng hợp lệ (cần đủ tk|mk|spc_f).');
      }

      const res = await fetch('/api/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ accounts, already_hashed, threads })
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Không thể khởi chạy');
      fetchJobs();
    }

    async function stopJobs() {
      await fetch('/api/stop', { method: 'POST' });
      fetchJobs();
    }

    async function clearFinished() {
      await fetch('/api/clear', { method: 'POST' });
      fetchJobs();
    }

    function fallbackCopy(text) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }

    function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
      }
      fallbackCopy(text);
    }

    function copyCustom() {
      const wantDone = document.getElementById('copyDone').checked;
      const wantError = document.getElementById('copyError').checked;
      if (!wantDone && !wantError) return alert('Hãy chọn ít nhất Thành công hoặc Thất bại.');

      const useTk = document.getElementById('fieldTk').checked;
      const useMk = document.getElementById('fieldMk').checked;
      const useSpcF = document.getElementById('fieldSpcF').checked;
      const useSpcSt = document.getElementById('fieldSpcSt').checked;
      if (!useTk && !useMk && !useSpcF && !useSpcSt) {
        return alert('Hãy chọn ít nhất 1 trường (tk / mk / spc_f / spc_st).');
      }

      const filtered = latestJobs.filter(j =>
        (wantDone && j.status === 'done') || (wantError && j.status === 'error')
      );
      if (!filtered.length) return alert('Không có kết quả nào khớp bộ lọc.');

      const lines = filtered.map(j => {
        const cols = [];
        if (useTk) cols.push(j.username || '');
        if (useMk) cols.push(j.password || '');
        if (useSpcF) cols.push(j.spc_f || '');
        if (useSpcSt) cols.push(j.spc_st || '');
        return cols.join('|');
      });
      copyText(lines.join('\\n'));
      alert(`Đã copy ${lines.length} dòng.`);
    }

    function toggleRaw(id) {
      if (expanded.has(id)) expanded.delete(id);
      else expanded.add(id);
      renderJobs();
    }

    function escapeHtml(str) {
      return String(str || '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
    }

    function renderJobs() {
      const body = document.getElementById('jobsBody');
      const total = latestJobs.length;
      const running = latestJobs.filter(j => j.status === 'running' || j.status === 'queued').length;
      const done = latestJobs.filter(j => j.status === 'done' && j.spc_st).length;
      const err = latestJobs.filter(j => j.status === 'error').length;
      document.getElementById('statsBar').innerHTML =
        `Tổng: <b>${total}</b> | Đang xử lý: <b>${running}</b> | Có SPC_ST: <b>${done}</b> | Lỗi: <b>${err}</b>`;

      body.innerHTML = latestJobs.map(j => {
        const badgeCls = `badge-${j.status}`;
        const spcCell = j.spc_st
          ? `<div class="mono">${escapeHtml(j.spc_st.slice(0, 28))}...</div><button class="mini-btn" onclick="copyText('${escapeHtml(j.spc_st)}')">Copy SPC_ST</button>`
          : `<span style="color:#9ca3af">${escapeHtml(j.message || '-')}</span>`;
        const rawHtml = expanded.has(j.id) && j.result
          ? `<pre>${escapeHtml(JSON.stringify(j.result, null, 2))}</pre>`
          : '';
        return `
          <tr>
            <td>${j.id}</td>
            <td class="mono">${escapeHtml(j.username)}</td>
            <td class="mono">${escapeHtml(j.proxy || '-')}</td>
            <td><span class="badge ${badgeCls}">${escapeHtml(j.status)}</span><div style="margin-top:4px;font-size:12px;color:#cbd5e1">${escapeHtml(j.step)}</div></td>
            <td>${spcCell}</td>
            <td>${j.result ? `<button class="mini-btn" onclick="toggleRaw(${j.id})">JSON</button>` : ''}${rawHtml}</td>
          </tr>
        `;
      }).join('');
    }

    async function fetchJobs() {
      try {
        const res = await fetch('/api/jobs');
        const data = await res.json();
        latestJobs = data.jobs || [];
        renderJobs();
      } catch (e) {}
    }

    setInterval(fetchJobs, 1000);
    fetchJobs();
  </script>
</body>
</html>
"""


def _run_batch_worker(job_ids, already_hashed, threads=5):
    """Chạy đa luồng các job HTTP login_by_spc_f."""
    def _process_one(jid):
        if stop_event.is_set():
            with jobs_lock:
                rem = next((j for j in jobs_store if j["id"] == jid), None)
                if rem and rem["status"] == "queued":
                    rem["status"] = "stopped"
                    rem["step"] = "Đã dừng"
                    rem["message"] = "Người dùng đã dừng"
            return

        with jobs_lock:
            job = next((j for j in jobs_store if j["id"] == jid), None)
            if not job or job["status"] != "queued":
                return
            job["status"] = "running"
            job["step"] = "Đang gửi request..."
            username = job["username"]
            password = job["_password"]
            spc_f = job["spc_f"]
            proxy = job["proxy"]

        try:
            res = login_by_spc_f(
                username=username,
                password=password,
                spc_f=spc_f,
                already_hashed=already_hashed,
                proxy=proxy,
            )
            status, msg = _summarize_result(res)
            with jobs_lock:
                target = next((j for j in jobs_store if j["id"] == jid), None)
                if target:
                    target["result"] = res
                    target["spc_st"] = res.get("spc_st")
                    target["spc_f"] = res.get("spc_f") or spc_f
                    target["status"] = status
                    target["step"] = "Hoàn tất"
                    target["message"] = msg
        except Exception as e:
            with jobs_lock:
                target = next((j for j in jobs_store if j["id"] == jid), None)
                if target:
                    target["status"] = "error"
                    target["step"] = "Lỗi"
                    target["message"] = str(e)

    max_workers = max(1, min(50, int(threads or 1)))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_process_one, jid) for jid in job_ids]
        for fut in futures:
            try:
                fut.result()
            except Exception:
                pass


@app.route("/")
def dashboard_index():
    return render_template_string(DASHBOARD_HTML)


@app.route("/api/jobs", methods=["GET"])
def api_jobs():
    with jobs_lock:
        safe_jobs = [
            {
                **{k: v for k, v in j.items() if k != "_password"},
                "password": j.get("_password", ""),
            }
            for j in jobs_store
        ]
    return jsonify({"jobs": safe_jobs})


@app.route("/api/start", methods=["POST"])
def api_start():
    global job_counter
    data = request.get_json(silent=True) or {}
    accounts = data.get("accounts") or []
    already_hashed = bool(data.get("already_hashed", False))
    threads = max(1, min(50, int(data.get("threads", 5))))

    if not accounts:
        return jsonify({"error": "Danh sách tài khoản trống"}), 400

    created_ids = []
    with jobs_lock:
        for acc in accounts:
            u = str(acc.get("username", "")).strip()
            p = str(acc.get("password", "")).strip()
            sf = clean_spc_f(acc.get("spc_f", ""))
            px = str(acc.get("proxy", "") or "").strip() or None
            if not u or not p or not sf:
                continue
            job_counter += 1
            jobs_store.append({
                "id": job_counter,
                "username": u,
                "_password": p,
                "spc_f": sf,
                "proxy": px,
                "status": "queued",
                "step": "Đang chờ lượt...",
                "spc_st": None,
                "message": "",
                "result": None,
            })
            created_ids.append(job_counter)

    if not created_ids:
        return jsonify({"error": "Không có tài khoản hợp lệ (cần tk, mk, spc_f)"}), 400

    stop_event.clear()
    Thread(
        target=_run_batch_worker,
        args=(created_ids, already_hashed, threads),
        daemon=True,
    ).start()
    return jsonify({"started": len(created_ids), "job_ids": created_ids})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    stop_event.set()
    with jobs_lock:
        for j in jobs_store:
            if j["status"] == "queued":
                j["status"] = "stopped"
                j["step"] = "Đã dừng"
                j["message"] = "Người dùng đã dừng"
    return jsonify({"ok": True})


@app.route("/api/clear", methods=["POST"])
def api_clear():
    with jobs_lock:
        jobs_store[:] = [j for j in jobs_store if j["status"] in ("queued", "running")]
    return jsonify({"ok": True})


def parse_cli_args():
    parser = argparse.ArgumentParser(description="Shopee Login by SPC_F (Pure HTTP)")
    parser.add_argument("--cli", action="store_true", help="Chạy chế độ nhập trên terminal thay vì Web")
    parser.add_argument("--port", type=int, default=2010, help="Cổng Web Dashboard (mặc định: 2010)")
    parser.add_argument("-u", "--username", help="Tài khoản hoặc chuỗi tk|mk|spc_f")
    parser.add_argument("-p", "--password", help="Mật khẩu Shopee")
    parser.add_argument("--spc-f", help="Giá trị cookie SPC_F")
    parser.add_argument("--proxy", help="Proxy HTTP (ip:port hoặc ip:port:user:pass)")
    parser.add_argument("--hashed", action="store_true", help="Mật khẩu đã là SHA-256(MD5)")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_cli_args()
    if args.cli or args.username or args.password is not None or args.spc_f:
        raw_u = (args.username or "").strip()
        if "|" in raw_u and args.password is None and not args.spc_f:
            parts = [x.strip() for x in raw_u.split("|")]
            user = parts[0]
            pwd = parts[1] if len(parts) > 1 else ""
            sf = parts[2] if len(parts) > 2 else ""
            px = args.proxy or (parts[3] if len(parts) > 3 else None)
        else:
            user = raw_u or input("Nhập tài khoản (tk hoặc tk|mk|spc_f): ").strip()
            if "|" in user and args.password is None and not args.spc_f:
                parts = [x.strip() for x in user.split("|")]
                user = parts[0]
                pwd = parts[1] if len(parts) > 1 else ""
                sf = parts[2] if len(parts) > 2 else ""
                px = args.proxy or (parts[3] if len(parts) > 3 else None)
            else:
                pwd = args.password if args.password is not None else input("Nhập mật khẩu: ").strip()
                sf = args.spc_f or input("Nhập SPC_F: ").strip()
                px = args.proxy
        res = login_by_spc_f(user, pwd, sf, already_hashed=args.hashed, proxy=px)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"🌐 Shopee Login by SPC_F Dashboard: http://127.0.0.1:{args.port}")
        app.run(host="0.0.0.0", port=args.port, threaded=True, use_reloader=False)
