import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', line_buffering=True)

import re  # FIX: moved to top-level (was imported inside clean_spc_st on every call)
import undetected_chromedriver as uc
import time
import json
import os
import queue
import tempfile
import shutil
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, request, jsonify, render_template_string
from threading import Lock, Thread

app = Flask(__name__)

NUM_BROWSERS = 5
driver_pool = queue.Queue()
all_workers = []
workers_lock = Lock()
uc_spawn_lock = Lock()  # Tránh xung đột khi uc.Chrome patch/khởi tạo file chromedriver cùng lúc
pool_status = {
    "total": NUM_BROWSERS,
    "ready": 0,
    "failed": 0,
    "initializing": True,
}

# ============================================================
# HTML TEMPLATE - Giao diện web cho người dùng
# ============================================================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Shopee Voucher Saver</title>
    <meta name="description" content="Tự động lưu mã giảm giá Shopee cho nhiều tài khoản cùng lúc">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }

        body {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            background: #0a0a1a;
            min-height: 100vh;
            color: #e0e0e0;
            overflow-x: hidden;
        }

        body::before {
            content: '';
            position: fixed;
            top: 0; left: 0;
            width: 100%; height: 100%;
            background:
                radial-gradient(ellipse at 20% 50%, rgba(238, 78, 46, 0.08) 0%, transparent 50%),
                radial-gradient(ellipse at 80% 20%, rgba(255, 107, 53, 0.06) 0%, transparent 50%),
                radial-gradient(ellipse at 50% 80%, rgba(168, 85, 247, 0.05) 0%, transparent 50%);
            z-index: 0;
            animation: bgPulse 8s ease-in-out infinite alternate;
        }

        @keyframes bgPulse {
            0% { opacity: 0.6; }
            100% { opacity: 1; }
        }

        .container {
            position: relative;
            z-index: 1;
            max-width: 860px;
            margin: 0 auto;
            padding: 40px 20px;
        }

        /* Header */
        .header {
            text-align: center;
            margin-bottom: 40px;
        }

        .logo {
            display: inline-flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 16px;
        }

        .logo-icon {
            width: 52px; height: 52px;
            background: linear-gradient(135deg, #ee4e2e, #ff6b35);
            border-radius: 16px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 26px;
            box-shadow: 0 8px 32px rgba(238, 78, 46, 0.3);
            animation: logoFloat 3s ease-in-out infinite;
        }

        @keyframes logoFloat {
            0%, 100% { transform: translateY(0); }
            50% { transform: translateY(-4px); }
        }

        .logo-text {
            font-size: 28px;
            font-weight: 800;
            background: linear-gradient(135deg, #ee4e2e, #ff8a5c, #ff6b35);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }

        .header p {
            color: #8a8aa0;
            font-size: 15px;
        }

        /* Browser Pool Status Banner */
        .pool-status {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            padding: 10px 18px;
            border-radius: 12px;
            font-size: 13px;
            font-weight: 500;
            margin-bottom: 24px;
            background: rgba(99, 102, 241, 0.08);
            border: 1px solid rgba(99, 102, 241, 0.2);
            color: #a5b4fc;
            transition: all 0.3s ease;
        }

        .pool-status.ready {
            background: rgba(34, 197, 94, 0.08);
            border-color: rgba(34, 197, 94, 0.2);
            color: #4ade80;
        }

        .pool-status.error {
            background: rgba(239, 68, 68, 0.08);
            border-color: rgba(239, 68, 68, 0.2);
            color: #f87171;
        }

        .pool-dot {
            width: 8px; height: 8px;
            border-radius: 50%;
            background: currentColor;
            animation: pulseDot 1.4s ease-in-out infinite;
        }

        .pool-status.ready .pool-dot {
            animation: none;
        }

        @keyframes pulseDot {
            0%, 100% { opacity: 0.35; transform: scale(0.9); }
            50% { opacity: 1; transform: scale(1.2); }
        }

        /* Card */
        .card {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 20px;
            padding: 32px;
            margin-bottom: 24px;
            backdrop-filter: blur(20px);
            transition: border-color 0.3s ease;
        }

        .card:hover {
            border-color: rgba(238, 78, 46, 0.15);
        }

        .card-title {
            font-size: 16px;
            font-weight: 600;
            color: #fff;
            margin-bottom: 20px;
            display: flex;
            align-items: center;
            gap: 10px;
        }

        .card-title .icon { font-size: 20px; }

        .card-title .badge {
            font-size: 11px;
            font-weight: 500;
            padding: 3px 10px;
            border-radius: 20px;
            background: rgba(238, 78, 46, 0.12);
            color: #ff8a5c;
        }

        .card-title .count-badge {
            font-size: 11px;
            font-weight: 600;
            padding: 3px 10px;
            border-radius: 20px;
            background: rgba(99, 102, 241, 0.15);
            color: #a5b4fc;
            margin-left: auto;
        }

        /* Form */
        .form-group {
            margin-bottom: 20px;
        }

        .form-group label {
            display: block;
            font-size: 13px;
            font-weight: 500;
            color: #a0a0b8;
            margin-bottom: 8px;
        }

        .form-group input,
        .form-group textarea {
            width: 100%;
            padding: 14px 16px;
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 12px;
            color: #fff;
            font-family: 'Inter', sans-serif;
            font-size: 14px;
            transition: all 0.3s ease;
            outline: none;
        }

        .form-group input:focus,
        .form-group textarea:focus {
            border-color: rgba(238, 78, 46, 0.5);
            background: rgba(255, 255, 255, 0.06);
            box-shadow: 0 0 0 3px rgba(238, 78, 46, 0.08);
        }

        .form-group input::placeholder,
        .form-group textarea::placeholder {
            color: #555570;
        }

        .form-group textarea {
            min-height: 120px;
            resize: vertical;
            line-height: 1.6;
        }

        .form-hint {
            font-size: 12px;
            color: #666680;
            margin-top: 6px;
        }

        /* Delay slider */
        .delay-row {
            display: flex;
            align-items: center;
            gap: 14px;
            margin-bottom: 20px;
        }

        .delay-row label {
            font-size: 13px;
            font-weight: 500;
            color: #a0a0b8;
            white-space: nowrap;
        }

        .delay-slider {
            -webkit-appearance: none;
            appearance: none;
            flex: 1;
            height: 6px;
            border-radius: 3px;
            background: rgba(255, 255, 255, 0.08);
            outline: none;
            cursor: pointer;
        }

        .delay-slider::-webkit-slider-thumb {
            -webkit-appearance: none;
            appearance: none;
            width: 18px;
            height: 18px;
            border-radius: 50%;
            background: linear-gradient(135deg, #ee4e2e, #ff6b35);
            cursor: pointer;
            box-shadow: 0 0 8px rgba(238, 78, 46, 0.4);
            transition: box-shadow 0.2s ease;
        }

        .delay-slider::-webkit-slider-thumb:hover {
            box-shadow: 0 0 14px rgba(238, 78, 46, 0.6);
        }

        .delay-value {
            font-size: 13px;
            font-weight: 600;
            color: #ff8a5c;
            min-width: 52px;
            text-align: right;
        }

        /* Buttons */
        .btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            padding: 14px 28px;
            border: none;
            border-radius: 12px;
            font-family: 'Inter', sans-serif;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            position: relative;
            overflow: hidden;
        }

        .btn::after {
            content: '';
            position: absolute;
            top: 0; left: -100%;
            width: 100%; height: 100%;
            background: linear-gradient(90deg, transparent, rgba(255,255,255,0.1), transparent);
            transition: left 0.5s ease;
        }

        .btn:hover::after { left: 100%; }

        .btn-primary {
            background: linear-gradient(135deg, #ee4e2e, #ff6b35);
            color: #fff;
            width: 100%;
            box-shadow: 0 4px 20px rgba(238, 78, 46, 0.25);
        }

        .btn-primary:hover {
            box-shadow: 0 8px 32px rgba(238, 78, 46, 0.4);
            transform: translateY(-1px);
        }

        .btn-primary:active { transform: translateY(0); }

        .btn-primary:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
            box-shadow: none;
        }

        .btn-primary:disabled::after { display: none; }

        .btn-stop {
            background: linear-gradient(135deg, #dc2626, #ef4444);
            color: #fff;
            width: 100%;
            box-shadow: 0 4px 20px rgba(220, 38, 38, 0.25);
            display: none;
        }

        .btn-stop:hover {
            box-shadow: 0 8px 32px rgba(220, 38, 38, 0.4);
            transform: translateY(-1px);
        }

        .spinner {
            display: none;
            width: 18px; height: 18px;
            border: 2px solid rgba(255,255,255,0.3);
            border-top-color: #fff;
            border-radius: 50%;
            animation: spin 0.7s linear infinite;
        }

        @keyframes spin { to { transform: rotate(360deg); } }

        .btn.loading .spinner { display: block; }
        .btn.loading .btn-text { display: none; }

        /* Mini live stats bar */
        .live-stats {
            display: none;
            gap: 12px;
            margin-top: 16px;
        }

        .live-stats.visible { display: flex; }

        .stat-pill {
            flex: 1;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 7px;
            padding: 10px 14px;
            border-radius: 12px;
            font-size: 13px;
            font-weight: 600;
        }

        .stat-pill.stat-total {
            background: rgba(99, 102, 241, 0.1);
            border: 1px solid rgba(99, 102, 241, 0.15);
            color: #a5b4fc;
        }

        .stat-pill.stat-ok {
            background: rgba(34, 197, 94, 0.08);
            border: 1px solid rgba(34, 197, 94, 0.15);
            color: #4ade80;
        }

        .stat-pill.stat-fail {
            background: rgba(239, 68, 68, 0.08);
            border: 1px solid rgba(239, 68, 68, 0.15);
            color: #f87171;
        }

        .stat-pill.stat-speed {
            background: rgba(251, 191, 36, 0.08);
            border: 1px solid rgba(251, 191, 36, 0.15);
            color: #fbbf24;
        }

        /* Progress */
        .progress-container {
            display: none;
            margin-top: 20px;
        }

        .progress-bar-bg {
            width: 100%;
            height: 6px;
            background: rgba(255, 255, 255, 0.06);
            border-radius: 3px;
            overflow: hidden;
        }

        .progress-bar-fill {
            height: 100%;
            background: linear-gradient(90deg, #ee4e2e, #ff6b35);
            border-radius: 3px;
            transition: width 0.4s ease;
            width: 0%;
        }

        .progress-info {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-top: 8px;
        }

        .progress-text {
            font-size: 12px;
            color: #8a8aa0;
        }

        .progress-eta {
            font-size: 12px;
            color: #666680;
        }

        /* Results - live progress */
        .results-container {
            margin-top: 24px;
            max-height: 400px;
            overflow-y: auto;
        }

        .results-container::-webkit-scrollbar { width: 6px; }
        .results-container::-webkit-scrollbar-track { background: transparent; }
        .results-container::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }

        .result-item {
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.05);
            border-radius: 12px;
            padding: 14px 18px;
            margin-bottom: 8px;
            display: flex;
            align-items: center;
            gap: 14px;
            animation: slideIn 0.3s ease forwards;
            opacity: 0;
            transform: translateY(10px);
        }

        @keyframes slideIn {
            to { opacity: 1; transform: translateY(0); }
        }

        .result-item .account-index {
            font-size: 11px;
            font-weight: 700;
            color: #8a8aa0;
            background: rgba(255,255,255,0.05);
            padding: 4px 10px;
            border-radius: 8px;
            min-width: 36px;
            text-align: center;
        }

        .result-item .cookie-preview {
            font-family: 'JetBrains Mono', 'Fira Code', monospace;
            font-size: 12px;
            color: #a0a0b8;
            flex: 1;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .result-item .result-status {
            font-size: 12px;
            font-weight: 500;
            padding: 4px 12px;
            border-radius: 20px;
            white-space: nowrap;
        }

        .result-status.success {
            background: rgba(34, 197, 94, 0.1);
            color: #4ade80;
            border: 1px solid rgba(34, 197, 94, 0.15);
        }

        .result-status.error {
            background: rgba(239, 68, 68, 0.1);
            color: #f87171;
            border: 1px solid rgba(239, 68, 68, 0.15);
        }

        .result-status.pending {
            background: rgba(250, 204, 21, 0.1);
            color: #fbbf24;
            border: 1px solid rgba(250, 204, 21, 0.15);
        }

        .result-status.processing {
            background: rgba(99, 102, 241, 0.1);
            color: #a5b4fc;
            border: 1px solid rgba(99, 102, 241, 0.15);
        }

        /* Two-column result panels */
        .result-panels {
            display: none;
            grid-template-columns: 1fr 1fr;
            gap: 16px;
            margin-top: 24px;
        }

        .result-panel {
            background: rgba(255, 255, 255, 0.02);
            border-radius: 16px;
            padding: 20px;
            max-height: 500px;
            overflow-y: auto;
        }

        .result-panel::-webkit-scrollbar { width: 5px; }
        .result-panel::-webkit-scrollbar-track { background: transparent; }
        .result-panel::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }

        .panel-success { border: 1px solid rgba(34, 197, 94, 0.15); }
        .panel-fail    { border: 1px solid rgba(239, 68, 68, 0.15); }

        .panel-header {
            display: flex;
            align-items: center;
            gap: 8px;
            margin-bottom: 14px;
            padding-bottom: 12px;
            border-bottom: 1px solid rgba(255,255,255,0.06);
        }

        .panel-header .panel-icon { font-size: 18px; }

        .panel-header .panel-title {
            font-size: 14px;
            font-weight: 600;
            color: #fff;
            flex: 1;
        }

        .panel-header .panel-count {
            font-size: 12px;
            font-weight: 600;
            padding: 3px 10px;
            border-radius: 20px;
        }

        .panel-success .panel-count {
            background: rgba(34, 197, 94, 0.12);
            color: #4ade80;
        }

        .panel-fail .panel-count {
            background: rgba(239, 68, 68, 0.12);
            color: #f87171;
        }

        .panel-item {
            display: flex;
            align-items: center;
            gap: 10px;
            padding: 10px 12px;
            background: rgba(255,255,255,0.02);
            border: 1px solid rgba(255,255,255,0.04);
            border-radius: 10px;
            margin-bottom: 6px;
            animation: slideIn 0.3s ease forwards;
            opacity: 0;
            cursor: pointer;
            transition: background 0.2s ease, border-color 0.2s ease;
        }

        .panel-item:hover {
            background: rgba(255,255,255,0.05);
            border-color: rgba(238, 78, 46, 0.2);
        }

        /* Voucher Detail Modal */
        .modal-overlay {
            display: none;
            position: fixed;
            inset: 0;
            background: rgba(0,0,0,0.7);
            z-index: 10000;
            align-items: center;
            justify-content: center;
            backdrop-filter: blur(4px);
            animation: fadeIn 0.2s ease;
        }

        .modal-overlay.show { display: flex; }

        @keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }

        .modal-box {
            background: #13131f;
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 20px;
            padding: 28px;
            width: 480px;
            max-width: 95vw;
            max-height: 80vh;
            overflow-y: auto;
            box-shadow: 0 24px 80px rgba(0,0,0,0.6);
            animation: slideUp 0.25s ease;
        }

        @keyframes slideUp { from { transform: translateY(20px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }

        .modal-box::-webkit-scrollbar { width: 5px; }
        .modal-box::-webkit-scrollbar-track { background: transparent; }
        .modal-box::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }

        .modal-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 6px;
        }

        .modal-title {
            font-size: 16px;
            font-weight: 700;
            color: #fff;
        }

        .modal-close {
            width: 32px; height: 32px;
            background: rgba(255,255,255,0.06);
            border: none;
            border-radius: 8px;
            color: #a0a0b8;
            font-size: 16px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: background 0.2s;
        }

        .modal-close:hover { background: rgba(255,255,255,0.12); color: #fff; }

        .modal-cookie {
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            color: #666680;
            margin-bottom: 18px;
            word-break: break-all;
        }

        .modal-section-title {
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-bottom: 8px;
            margin-top: 14px;
        }

        .modal-section-title.ok  { color: #4ade80; }
        .modal-section-title.err { color: #f87171; }

        .voucher-tag {
            display: inline-flex;
            align-items: center;
            gap: 5px;
            padding: 5px 11px;
            border-radius: 8px;
            font-size: 12px;
            font-weight: 600;
            margin: 3px;
            font-family: 'JetBrains Mono', monospace;
        }

        .voucher-tag.ok {
            background: rgba(34, 197, 94, 0.1);
            border: 1px solid rgba(34, 197, 94, 0.2);
            color: #4ade80;
        }

        .voucher-tag.err {
            background: rgba(239, 68, 68, 0.1);
            border: 1px solid rgba(239, 68, 68, 0.2);
            color: #f87171;
        }

        .voucher-tag-wrap { flex-wrap: wrap; display: flex; }

        .panel-item .item-index {
            font-size: 11px;
            font-weight: 700;
            color: #666;
            min-width: 28px;
            text-align: center;
        }

        .panel-item .item-cookie {
            font-family: 'JetBrains Mono', 'Fira Code', monospace;
            font-size: 11px;
            color: #8a8aa0;
            flex: 1;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .panel-item .item-detail {
            font-size: 11px;
            color: #666;
            white-space: nowrap;
        }

        .btn-copy {
            padding: 5px 12px;
            font-size: 11px;
            font-weight: 600;
            border: 1px solid rgba(255,255,255,0.1);
            background: rgba(255,255,255,0.05);
            color: #c0c0d0;
            border-radius: 8px;
            cursor: pointer;
            transition: all 0.2s ease;
            white-space: nowrap;
            font-family: 'Inter', sans-serif;
        }

        .btn-copy:hover {
            background: rgba(255,255,255,0.1);
            color: #fff;
            border-color: rgba(255,255,255,0.2);
        }

        .btn-copy.copied {
            background: rgba(34, 197, 94, 0.15);
            border-color: rgba(34, 197, 94, 0.3);
            color: #4ade80;
        }

        /* Panel action buttons row */
        .panel-actions {
            display: none;
            gap: 8px;
            margin-top: 10px;
        }

        .panel-actions.visible { display: flex; }

        .btn-action {
            flex: 1;
            padding: 8px 12px;
            font-size: 12px;
            font-weight: 600;
            border: 1px solid rgba(255,255,255,0.1);
            background: rgba(255,255,255,0.05);
            color: #c0c0d0;
            border-radius: 10px;
            cursor: pointer;
            transition: all 0.2s ease;
            font-family: 'Inter', sans-serif;
            text-align: center;
        }

        .btn-action:hover {
            background: rgba(255,255,255,0.1);
            color: #fff;
        }

        .btn-action.copied,
        .btn-action.exported {
            background: rgba(34, 197, 94, 0.15);
            border-color: rgba(34, 197, 94, 0.3);
            color: #4ade80;
        }

        /* Summary */
        .summary-bar {
            display: none;
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 14px;
            padding: 18px 24px;
            margin-top: 20px;
            text-align: center;
        }

        .summary-bar .summary-text {
            font-size: 15px;
            font-weight: 600;
            color: #fff;
        }

        .summary-bar .count-success { color: #4ade80; }
        .summary-bar .count-fail    { color: #f87171; }

        /* Toast */
        .toast {
            position: fixed;
            top: 24px; right: 24px;
            padding: 14px 24px;
            border-radius: 12px;
            font-size: 14px;
            font-weight: 500;
            z-index: 9999;
            transform: translateX(120%);
            transition: transform 0.4s cubic-bezier(0.68, -0.55, 0.265, 1.55);
            max-width: 400px;
            backdrop-filter: blur(20px);
        }

        .toast.show { transform: translateX(0); }

        .toast.success {
            background: rgba(34, 197, 94, 0.15);
            border: 1px solid rgba(34, 197, 94, 0.2);
            color: #4ade80;
        }

        .toast.error {
            background: rgba(239, 68, 68, 0.15);
            border: 1px solid rgba(239, 68, 68, 0.2);
            color: #f87171;
        }

        /* Footer */
        .footer {
            text-align: center;
            margin-top: 40px;
            padding-top: 24px;
            border-top: 1px solid rgba(255, 255, 255, 0.04);
        }

        .footer p {
            font-size: 12px;
            color: #555570;
        }

        @media (max-width: 640px) {
            .container { padding: 24px 16px; }
            .card { padding: 24px 20px; }
            .logo-text { font-size: 22px; }
            .result-panels { grid-template-columns: 1fr; }
            .panel-item { flex-wrap: wrap; }
            .live-stats { flex-wrap: wrap; }
        }
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <div class="header">
            <div class="logo">
                <div class="logo-icon">🎟️</div>
                <span class="logo-text">Voucher Saver</span>
            </div>
            <p>Tự động lưu mã giảm giá Shopee cho nhiều tài khoản cùng lúc (Đa luồng x5)</p>
        </div>

        <!-- Browser Pool Status -->
        <div class="pool-status" id="poolStatus">
            <span class="pool-dot"></span>
            <span id="poolStatusText">Đang khởi tạo 5 trình duyệt... (Bạn có thể nhập thông tin ngay)</span>
        </div>

        <!-- Voucher Code Card -->
        <div class="card">
            <div class="card-title">
                <span class="icon">🏷️</span>
                Mã giảm giá
                <span class="badge">Bắt buộc</span>
                <span class="count-badge" id="voucherCount">0 mã</span>
            </div>
            <div class="form-group">
                <label for="voucher_codes">Nhập mã voucher (mỗi mã một dòng)</label>
                <textarea id="voucher_codes" rows="5" placeholder="SHOPEE2024&#10;FREESHIP50K&#10;GIAMGIA30&#10;..."></textarea>
                <div class="form-hint">Mỗi dòng là 1 mã voucher. Tool sẽ lưu TẤT CẢ mã cho từng tài khoản bên dưới.</div>
            </div>
        </div>

        <!-- Cookies Card -->
        <div class="card">
            <div class="card-title">
                <span class="icon">🔑</span>
                Danh sách Cookie
                <span class="badge">Bắt buộc</span>
                <span class="count-badge" id="cookieCount">0 tài khoản</span>
            </div>
            <div class="form-group">
                <label for="cookies">Nhập cookie SPC_ST (mỗi cookie một dòng = 1 tài khoản)</label>
                <textarea id="cookies" rows="6" placeholder="Cookie tài khoản 1 (SPC_ST)&#10;Cookie tài khoản 2 (SPC_ST)&#10;Cookie tài khoản 3 (SPC_ST)&#10;..."></textarea>
                <div class="form-hint">Mỗi dòng là 1 cookie SPC_ST ứng với 1 tài khoản Shopee.</div>
            </div>

            <!-- Delay Slider -->
            <div class="delay-row">
                <label for="delaySlider">⏱️ Delay giữa mỗi request:</label>
                <input type="range" id="delaySlider" class="delay-slider" min="300" max="3000" step="100" value="1200">
                <span class="delay-value" id="delayValue">1200ms</span>
            </div>

            <button class="btn btn-primary" id="btnSave" onclick="startSaving()">
                <span class="btn-text">🚀 Bắt đầu lưu voucher</span>
                <span class="spinner"></span>
            </button>

            <button class="btn btn-stop" id="btnStop" onclick="stopSaving()">
                ⏹️ Dừng lại
            </button>

            <!-- Mini live stats -->
            <div class="live-stats" id="liveStats">
                <div class="stat-pill stat-total">
                    <span>📊</span>
                    <span id="statTotal">0/0</span>
                </div>
                <div class="stat-pill stat-ok">
                    <span>✅</span>
                    <span id="statOk">0</span>
                </div>
                <div class="stat-pill stat-fail">
                    <span>❌</span>
                    <span id="statFail">0</span>
                </div>
                <div class="stat-pill stat-speed">
                    <span>⚡</span>
                    <span id="statSpeed">0 req/min</span>
                </div>
            </div>

            <!-- Progress -->
            <div class="progress-container" id="progressContainer">
                <div class="progress-bar-bg">
                    <div class="progress-bar-fill" id="progressBar"></div>
                </div>
                <div class="progress-info">
                    <div class="progress-text" id="progressText">Đang xử lý...</div>
                    <div class="progress-eta" id="progressEta"></div>
                </div>
            </div>

            <!-- Live Results (during processing) -->
            <div class="results-container" id="resultsContainer"></div>

            <!-- Summary -->
            <div class="summary-bar" id="summaryBar">
                <div class="summary-text" id="summaryText"></div>
            </div>
        </div>

        <!-- Two-column result panels (after done) -->
        <div class="result-panels" id="resultPanels">
            <!-- Success Panel -->
            <div class="result-panel panel-success">
                <div class="panel-header">
                    <span class="panel-icon">✅</span>
                    <span class="panel-title">Lưu thành công</span>
                    <span class="panel-count" id="successPanelCount">0</span>
                </div>
                <div id="successList"></div>
                <div class="panel-actions" id="successActions">
                    <button class="btn-action" id="btnCopyAllSuccess" onclick="copyAllCookies('success')">📋 Copy tất cả</button>
                    <button class="btn-action" id="btnExportSuccess" onclick="exportCookies('success')">💾 Tải file .txt</button>
                </div>
            </div>

            <!-- Fail Panel -->
            <div class="result-panel panel-fail">
                <div class="panel-header">
                    <span class="panel-icon">❌</span>
                    <span class="panel-title">Lưu thất bại</span>
                    <span class="panel-count" id="failPanelCount">0</span>
                </div>
                <div id="failList"></div>
                <div class="panel-actions" id="failActions">
                    <button class="btn-action" id="btnCopyAllFail" onclick="copyAllCookies('fail')">📋 Copy tất cả</button>
                    <button class="btn-action" id="btnExportFail" onclick="exportCookies('fail')">💾 Tải file .txt</button>
                </div>
            </div>
        </div>

        <div class="footer">
            <p>Shopee Voucher Saver • Powered by Undetected Chromedriver</p>
        </div>
    </div>

    <div class="toast" id="toast"></div>

    <!-- Voucher Detail Modal -->
    <div class="modal-overlay" id="voucherModal" onclick="closeModal(event)">
        <div class="modal-box" id="voucherModalBox">
            <div class="modal-header">
                <span class="modal-title">Chi tiết voucher</span>
                <button class="modal-close" onclick="document.getElementById('voucherModal').classList.remove('show')">✕</button>
            </div>
            <div class="modal-cookie" id="modalCookie"></div>
            <div id="modalOkSection"></div>
            <div id="modalErrSection"></div>
        </div>
    </div>

    <script>
        let isStopped = false;
        let successCookies = [];
        let failCookies = [];
        let startTime = null;
        let doneOpsGlobal = 0;
        let totalOpsGlobal = 0;
        let poolReadyCount = 0;
        const CONCURRENCY = 5;

        // Poll trạng thái 5 trình duyệt
        async function pollPoolStatus() {
            const el = document.getElementById('poolStatus');
            const textEl = document.getElementById('poolStatusText');
            try {
                const res = await fetch('/api/status');
                const data = await res.json();
                poolReadyCount = data.ready || 0;
                const total = data.total || 5;
                const failed = data.failed || 0;

                if (data.initializing) {
                    el.className = 'pool-status';
                    textEl.textContent = `Đang khởi tạo trình duyệt: ${poolReadyCount}/${total} sẵn sàng... (Bạn có thể nhập thông tin ngay)`;
                    setTimeout(pollPoolStatus, 1500);
                } else if (poolReadyCount > 0) {
                    el.className = 'pool-status ready';
                    textEl.textContent = `✅ ${poolReadyCount}/${total} trình duyệt sẵn sàng • Chế độ đa luồng x${poolReadyCount} (${data.available} rảnh)`;
                    setTimeout(pollPoolStatus, 5000);
                } else {
                    el.className = 'pool-status error';
                    textEl.textContent = `❌ Không khởi tạo được trình duyệt nào (${failed}/${total} lỗi)`;
                }
            } catch (e) {
                setTimeout(pollPoolStatus, 2000);
            }
        }
        pollPoolStatus();

        // Delay slider
        const delaySlider = document.getElementById('delaySlider');
        const delayValueEl = document.getElementById('delayValue');
        delaySlider.addEventListener('input', () => {
            delayValueEl.textContent = delaySlider.value + 'ms';
        });

        // Đếm số cookie & voucher khi nhập
        const cookiesArea = document.getElementById('cookies');
        const vouchersArea = document.getElementById('voucher_codes');

        cookiesArea.addEventListener('input', updateCookieCount);
        vouchersArea.addEventListener('input', updateVoucherCount);

        function updateCookieCount() {
            const lines = cookiesArea.value.split('\\n').filter(l => l.trim().length > 10);
            document.getElementById('cookieCount').textContent = lines.length + ' tài khoản';
        }

        function updateVoucherCount() {
            const lines = vouchersArea.value.split('\\n').filter(l => l.trim().length > 0);
            document.getElementById('voucherCount').textContent = lines.length + ' mã';
        }

        // Load từ localStorage
        const savedCookies = localStorage.getItem('shopee_cookies_list');
        if (savedCookies) {
            cookiesArea.value = savedCookies;
            updateCookieCount();
        }
        const savedVouchers = localStorage.getItem('shopee_voucher_codes');
        if (savedVouchers) {
            vouchersArea.value = savedVouchers;
            updateVoucherCount();
        }

        // Auto save khi thay đổi
        cookiesArea.addEventListener('change', function() {
            localStorage.setItem('shopee_cookies_list', this.value);
        });
        vouchersArea.addEventListener('change', function() {
            localStorage.setItem('shopee_voucher_codes', this.value);
        });

        function showToast(message, type = 'success') {
            const toast = document.getElementById('toast');
            toast.textContent = message;
            toast.className = 'toast ' + type + ' show';
            setTimeout(() => toast.classList.remove('show'), 3500);
        }

        function maskCookie(cookie) {
            if (cookie.length <= 20) return cookie;
            return cookie.substring(0, 8) + '···' + cookie.substring(cookie.length - 8);
        }

        function copyCookie(cookie, btnEl) {
            navigator.clipboard.writeText(cookie).then(() => {
                btnEl.textContent = '✓ Copied';
                btnEl.classList.add('copied');
                setTimeout(() => {
                    btnEl.textContent = '📋 Copy';
                    btnEl.classList.remove('copied');
                }, 1500);
            });
        }

        // FIX: copy plain text (1 dòng 1 cookie) thay vì JSON
        function copyAllCookies(type) {
            const list = type === 'success' ? successCookies : failCookies;
            const text = list.map(item => item.cookie).join('\\n');
            const btnId = type === 'success' ? 'btnCopyAllSuccess' : 'btnCopyAllFail';
            const btn = document.getElementById(btnId);
            navigator.clipboard.writeText(text).then(() => {
                btn.textContent = '✓ Đã copy ' + list.length + ' cookie!';
                btn.classList.add('copied');
                showToast('📋 Đã copy ' + list.length + ' cookie vào clipboard!', 'success');
                setTimeout(() => {
                    btn.textContent = '📋 Copy tất cả';
                    btn.classList.remove('copied');
                }, 2000);
            });
        }

        // NEW: export file .txt
        function exportCookies(type) {
            const list = type === 'success' ? successCookies : failCookies;
            const text = list.map(item => item.cookie).join('\\n');
            const blob = new Blob([text], { type: 'text/plain' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            const timestamp = new Date().toISOString().slice(0, 16).replace('T', '_').replace(':', '-');
            a.href = url;
            a.download = `cookies_${type}_${timestamp}.txt`;
            a.click();
            URL.revokeObjectURL(url);
            const btnId = type === 'success' ? 'btnExportSuccess' : 'btnExportFail';
            const btn = document.getElementById(btnId);
            btn.textContent = '✓ Đã tải!';
            btn.classList.add('exported');
            setTimeout(() => {
                btn.textContent = '💾 Tải file .txt';
                btn.classList.remove('exported');
            }, 2000);
        }

        function stopSaving() {
            isStopped = true;
            document.getElementById('btnStop').style.display = 'none';
            showToast('⏹️ Đã dừng lại!', 'error');
        }

        // ETA + speed helper
        function updateEta() {
            if (!startTime || doneOpsGlobal === 0) {
                document.getElementById('progressEta').textContent = '';
                document.getElementById('statSpeed').textContent = '0 req/min';
                return;
            }
            const elapsed = (Date.now() - startTime) / 1000; // seconds
            const speed = doneOpsGlobal / elapsed; // req/s
            const remaining = totalOpsGlobal - doneOpsGlobal;
            const etaSec = remaining / speed;

            const rpmVal = Math.round(speed * 60);
            document.getElementById('statSpeed').textContent = rpmVal + ' req/min';

            if (etaSec < 60) {
                document.getElementById('progressEta').textContent = `ETA ~${Math.round(etaSec)}s`;
            } else {
                const m = Math.floor(etaSec / 60);
                const s = Math.round(etaSec % 60);
                document.getElementById('progressEta').textContent = `ETA ~${m}m ${s}s`;
            }
        }

        function buildResultPanels() {
            const panels = document.getElementById('resultPanels');
            const successList = document.getElementById('successList');
            const failList = document.getElementById('failList');

            successList.innerHTML = '';
            failList.innerHTML = '';

            // Success items - dùng DOM API thay vì innerHTML để tránh XSS
            successCookies.forEach((item, idx) => {
                const div = document.createElement('div');
                div.className = 'panel-item';
                div.style.animationDelay = (idx * 0.03) + 's';
                div.title = 'Click để xem chi tiết mã đã lưu';
                div.innerHTML = `
                    <span class="item-index">${idx + 1}</span>
                    <span class="item-cookie">${maskCookie(item.cookie)}</span>
                    <span class="item-detail">${item.successCount}/${item.totalVouchers} mã 🔍</span>
                `;
                const btn = document.createElement('button');
                btn.className = 'btn-copy';
                btn.textContent = '📋 Copy';
                btn.addEventListener('click', (e) => { e.stopPropagation(); copyCookie(item.cookie, btn); });
                div.appendChild(btn);
                div.addEventListener('click', () => showVoucherDetail(item));
                successList.appendChild(div);
            });

            // Fail items
            failCookies.forEach((item, idx) => {
                const div = document.createElement('div');
                div.className = 'panel-item';
                div.style.animationDelay = (idx * 0.03) + 's';
                div.title = 'Click để xem chi tiết mã';
                div.innerHTML = `
                    <span class="item-index">${idx + 1}</span>
                    <span class="item-cookie">${maskCookie(item.cookie)}</span>
                    <span class="item-detail">${item.errors.join(', ')} 🔍</span>
                `;
                const btn = document.createElement('button');
                btn.className = 'btn-copy';
                btn.textContent = '📋 Copy';
                btn.addEventListener('click', (e) => { e.stopPropagation(); copyCookie(item.cookie, btn); });
                div.appendChild(btn);
                div.addEventListener('click', () => showVoucherDetail(item));
                failList.appendChild(div);
            });

            document.getElementById('successPanelCount').textContent = successCookies.length;
            document.getElementById('failPanelCount').textContent = failCookies.length;

            // Show/hide action buttons
            const successActions = document.getElementById('successActions');
            const failActions = document.getElementById('failActions');
            if (successCookies.length > 0) successActions.classList.add('visible');
            else successActions.classList.remove('visible');
            if (failCookies.length > 0) failActions.classList.add('visible');
            else failActions.classList.remove('visible');

            panels.style.display = 'grid';
        }

        async function startSaving() {
            const vouchersRaw = document.getElementById('voucher_codes').value.trim();
            const cookiesRaw = document.getElementById('cookies').value.trim();

            if (!vouchersRaw) {
                showToast('⚠️ Vui lòng nhập mã voucher!', 'error');
                return;
            }
            if (!cookiesRaw) {
                showToast('⚠️ Vui lòng nhập danh sách cookie!', 'error');
                return;
            }

            const vouchers = vouchersRaw.split('\\n').map(c => c.trim()).filter(c => c.length > 0);
            const cookies = cookiesRaw.split('\\n').map(c => c.trim()).filter(c => c.length > 10);

            if (vouchers.length === 0) {
                showToast('⚠️ Không tìm thấy mã voucher hợp lệ!', 'error');
                return;
            }
            if (cookies.length === 0) {
                showToast('⚠️ Không tìm thấy cookie hợp lệ!', 'error');
                return;
            }

            const delayMs = parseInt(delaySlider.value, 10);

            // Save to localStorage
            localStorage.setItem('shopee_cookies_list', cookiesRaw);
            localStorage.setItem('shopee_voucher_codes', vouchersRaw);

            // Reset state
            isStopped = false;
            successCookies = [];
            failCookies = [];
            startTime = Date.now();
            doneOpsGlobal = 0;
            totalOpsGlobal = cookies.length * vouchers.length;

            const btn = document.getElementById('btnSave');
            const btnStop = document.getElementById('btnStop');
            const resultsContainer = document.getElementById('resultsContainer');
            const progressContainer = document.getElementById('progressContainer');
            const progressBar = document.getElementById('progressBar');
            const progressText = document.getElementById('progressText');
            const summaryBar = document.getElementById('summaryBar');
            const resultPanels = document.getElementById('resultPanels');
            const liveStats = document.getElementById('liveStats');

            btn.classList.add('loading');
            btn.disabled = true;
            btn.style.display = 'none';
            btnStop.style.display = 'flex';
            resultsContainer.innerHTML = '';
            progressContainer.style.display = 'block';
            summaryBar.style.display = 'none';
            resultPanels.style.display = 'none';
            progressBar.style.width = '0%';
            liveStats.classList.add('visible');

            let totalSuccess = 0;
            let totalFail = 0;

            // Tạo sẵn các dòng kết quả theo đúng thứ tự #1..#N
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i];
                const accountId = 'account-' + i;
                const rowDiv = document.createElement('div');
                rowDiv.className = 'result-item';
                rowDiv.id = accountId;
                rowDiv.style.animationDelay = Math.min(i * 0.05, 0.5) + 's';
                rowDiv.style.borderLeft = '3px solid #ee4e2e';
                rowDiv.innerHTML = `
                    <span class="account-index">#${i + 1}</span>
                    <span class="cookie-preview">${maskCookie(cookie)}</span>
                    <span class="result-status processing" id="${accountId}-status">⏳ Chờ...</span>
                `;
                resultsContainer.appendChild(rowDiv);
            }

            // Chạy đa luồng tối đa CONCURRENCY (5) tài khoản song song
            let nextIndex = 0;
            const workerCount = Math.min(Math.max(poolReadyCount, 1), CONCURRENCY, cookies.length);

            async function runAccountWorker() {
                while (!isStopped) {
                    const i = nextIndex++;
                    if (i >= cookies.length) break;

                    const cookie = cookies[i];
                    const accountId = 'account-' + i;

                    let accSuccess = 0;
                    let accFail = 0;
                    let accErrors = [];
                    let voucherDetails = []; // [{code, ok, msg}]

                    for (let j = 0; j < vouchers.length; j++) {
                        if (isStopped) break;

                        const code = vouchers[j];
                        doneOpsGlobal++;
                        const pct = (doneOpsGlobal / totalOpsGlobal * 100).toFixed(1);
                        progressText.textContent = `Đang chạy ${workerCount} luồng • TK ${i + 1}/${cookies.length} • ${code} (${pct}%)`;
                        progressBar.style.width = pct + '%';

                        // Live stats update
                        document.getElementById('statTotal').textContent = `${doneOpsGlobal}/${totalOpsGlobal}`;
                        document.getElementById('statOk').textContent = totalSuccess;
                        document.getElementById('statFail').textContent = totalFail;
                        updateEta();

                        // Update account status live
                        const accStatusEl = document.getElementById(accountId + '-status');
                        if (accStatusEl) {
                            accStatusEl.textContent = `⏳ ${j + 1}/${vouchers.length}`;
                        }

                        try {
                            const res = await fetch('/api/save_voucher', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({
                                    voucher_code: code,
                                    spc_st: cookie
                                })
                            });
                            const data = await res.json();

                            if (data.success || data.error_code === 0) {
                                accSuccess++;
                                totalSuccess++;
                                voucherDetails.push({ code, ok: true, msg: data.message || 'Thành công' });
                            } else {
                                accFail++;
                                totalFail++;
                                const errMsg = data.error_msg || ('Lỗi ' + data.error_code);
                                accErrors.push(errMsg);
                                voucherDetails.push({ code, ok: false, msg: errMsg });
                            }
                        } catch (err) {
                            accFail++;
                            totalFail++;
                            accErrors.push('Lỗi kết nối');
                            voucherDetails.push({ code, ok: false, msg: 'Lỗi kết nối' });
                        }

                        // Configurable delay
                        if (j < vouchers.length - 1 && !isStopped && delayMs > 0) {
                            await new Promise(r => setTimeout(r, delayMs));
                        }
                    }

                    // Cập nhật status tài khoản
                    const finalStatusEl = document.getElementById(accountId + '-status');
                    if (finalStatusEl) {
                        if (accSuccess === vouchers.length) {
                            finalStatusEl.className = 'result-status success';
                            finalStatusEl.textContent = `✓ ${accSuccess}/${vouchers.length}`;
                        } else if (accSuccess > 0) {
                            finalStatusEl.className = 'result-status pending';
                            finalStatusEl.textContent = `⚠ ${accSuccess}/${vouchers.length}`;
                        } else {
                            finalStatusEl.className = 'result-status error';
                            finalStatusEl.textContent = `✗ 0/${vouchers.length}`;
                        }
                    }

                    // Phân loại vào success hoặc fail
                    if (accSuccess > 0) {
                        successCookies.push({
                            cookie: cookie,
                            successCount: accSuccess,
                            totalVouchers: vouchers.length,
                            voucherDetails: voucherDetails
                        });
                    }
                    if (accFail > 0) {
                        const uniqueErrors = [...new Set(accErrors)].slice(0, 2);
                        failCookies.push({
                            cookie: cookie,
                            failCount: accFail,
                            totalVouchers: vouchers.length,
                            errors: uniqueErrors,
                            voucherDetails: voucherDetails
                        });
                    }
                }
            }

            await Promise.all(Array.from({ length: workerCount }, () => runAccountWorker()));

            // Done
            btn.classList.remove('loading');
            btn.disabled = false;
            btn.style.display = 'flex';
            btnStop.style.display = 'none';
            progressBar.style.width = '100%';
            progressText.textContent = isStopped ? 'Đã dừng!' : 'Hoàn tất!';
            document.getElementById('progressEta').textContent = '';

            summaryBar.style.display = 'block';
            document.getElementById('summaryText').innerHTML =
                `${cookies.length} tài khoản × ${vouchers.length} mã — ` +
                `<span class="count-success">${totalSuccess} thành công</span> · ` +
                `<span class="count-fail">${totalFail} thất bại</span>`;

            // Build two-column panels
            buildResultPanels();

            if (totalSuccess > 0) {
                showToast(`✅ Lưu thành công ${totalSuccess}/${totalOpsGlobal} lượt!`, 'success');
            } else {
                showToast(`❌ Không lưu được voucher nào!`, 'error');
            }
        }

        function showVoucherDetail(item) {
            const modal = document.getElementById('voucherModal');
            const details = item.voucherDetails || [];

            document.getElementById('modalCookie').textContent = item.cookie;

            const okList  = details.filter(d => d.ok);
            const errList = details.filter(d => !d.ok);

            let okHtml = '';
            if (okList.length > 0) {
                okHtml = `<div class="modal-section-title ok">✅ Lưu thành công (${okList.length})</div>`;
                okHtml += '<div class="voucher-tag-wrap">';
                okList.forEach(d => {
                    okHtml += `<span class="voucher-tag ok">✓ ${d.code}</span>`;
                });
                okHtml += '</div>';
            }

            let errHtml = '';
            if (errList.length > 0) {
                errHtml = `<div class="modal-section-title err">❌ Thất bại (${errList.length})</div>`;
                errHtml += '<div class="voucher-tag-wrap">';
                errList.forEach(d => {
                    errHtml += `<span class="voucher-tag err" title="${d.msg}">✗ ${d.code}</span>`;
                });
                errHtml += '</div>';
            }

            document.getElementById('modalOkSection').innerHTML  = okHtml;
            document.getElementById('modalErrSection').innerHTML = errHtml;

            modal.classList.add('show');
        }

        function closeModal(event) {
            // Chỉ đóng khi click vào overlay (ngoài modal box)
            if (event.target === document.getElementById('voucherModal')) {
                document.getElementById('voucherModal').classList.remove('show');
            }
        }
    </script>
</body>
</html>
"""


# ============================================================
# DRIVER & HELPER FUNCTIONS
# ============================================================

# Parameterized JS template — voucher_code passed via arguments[0], not f-string injection
# FIX: avoids XSS/JS-injection risk and avoids re-creating JS string on every call
_SAVE_VOUCHER_JS = """
let callback = arguments[arguments.length - 1];
let voucherCode = arguments[0];

try {
    let csrfMatch = document.cookie.match(/csrftoken=([^;]+)/);
    let csrf = csrfMatch ? csrfMatch[1] : '';
    if (!csrf) {
        csrf = 'A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6';
        document.cookie = `csrftoken=${csrf}; path=/; domain=.shopee.vn`;
    }

    let szToken = '';
    try {
        let dpHeaders = document.cookie.match(/dp-headers-ssr=([^;]+)/);
        if (dpHeaders) {
            let decoded = decodeURIComponent(dpHeaders[1]);
            let parsed = JSON.parse(decoded);
            szToken = parsed.headers['sz-token'] || '';
        }
    } catch(e) {}

    let headers = {
        'Content-Type': 'application/json',
        'x-csrftoken': csrf,
        'x-api-source': 'pc',
        'x-requested-with': 'XMLHttpRequest',
        'x-shopee-language': 'vi',
        'accept': 'application/json',
    };

    if (szToken) {
        headers['af-ac-enc-sz-token'] = szToken;
    }

    let controller = new AbortController();
    let timeoutId = setTimeout(() => controller.abort(), 10000);

    fetch('https://shopee.vn/api/v2/voucher_wallet/save_voucher', {
        method: 'POST',
        headers: headers,
        body: JSON.stringify({ voucher_code: voucherCode }),
        credentials: 'include',
        signal: controller.signal
    }).then(res => {
        clearTimeout(timeoutId);
        return res.json();
    }).then(data => {
        callback(data);
    }).catch(err => {
        clearTimeout(timeoutId);
        callback({"error": "Fetch Error", "message": err.toString()});
    });

} catch(outerErr) {
    callback({"error": "JS Error", "message": outerErr.toString()});
}
"""


def _detect_chrome():
    """Tự động tìm chrome.exe và đọc major version thực tế (tương thích khi Chrome tự update)."""
    chrome_exe = None
    if os.name == 'nt':
        for env_key in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA', 'PROGRAMW6432'):
            base = os.environ.get(env_key)
            if base:
                candidate = os.path.normpath(os.path.join(base, 'Google', 'Chrome', 'Application', 'chrome.exe'))
                if os.path.exists(candidate) and os.access(candidate, os.X_OK):
                    chrome_exe = candidate
                    break
        if not chrome_exe:
            try:
                import winreg
                for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        with winreg.OpenKey(root, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe') as key:
                            val, _ = winreg.QueryValueEx(key, None)
                            if val and os.path.exists(val):
                                chrome_exe = os.path.normpath(val)
                                break
                    except OSError:
                        continue
            except Exception:
                pass
    if not chrome_exe:
        chrome_exe = uc.find_chrome_executable()

    version_main = None
    if chrome_exe and os.name == 'nt':
        try:
            import ctypes
            size = ctypes.windll.version.GetFileVersionInfoSizeW(chrome_exe, None)
            if size:
                buf = ctypes.create_string_buffer(size)
                if ctypes.windll.version.GetFileVersionInfoW(chrome_exe, 0, size, buf):
                    val_ptr = ctypes.c_void_p()
                    val_len = ctypes.c_uint()
                    if ctypes.windll.version.VerQueryValueW(buf, '\\', ctypes.byref(val_ptr), ctypes.byref(val_len)):
                        ms = ctypes.c_uint32.from_address(val_ptr.value + 8).value
                        version_main = ms >> 16
        except Exception as e:
            print(f"⚠️  Không đọc được version Chrome ({chrome_exe}): {e}")
    elif chrome_exe:
        try:
            import subprocess
            out = subprocess.check_output([chrome_exe, '--version'], text=True, timeout=5)
            m = re.search(r'(\d+)\.', out)
            if m:
                version_main = int(m.group(1))
        except Exception as e:
            print(f"⚠️  Không đọc được version Chrome ({chrome_exe}): {e}")
    return chrome_exe, version_main


def _build_chrome_options(profile_dir, chrome_major):
    """Tạo mới ChromeOptions (không tái sử dụng vì uc.Chrome mutate options)."""
    options = uc.ChromeOptions()
    options.add_argument('--disable-blink-features=AutomationControlled')
    options.add_argument(f'--user-data-dir={profile_dir}')
    options.add_argument('--no-first-run')
    options.add_argument('--no-default-browser-check')
    # Headless stealth: dùng --headless=new thay vì headless=True
    # để tránh User-Agent bị gắn "HeadlessChrome" → WAF Shopee không detect được
    options.add_argument('--headless=new')
    options.add_argument('--window-size=1920,1080')
    options.add_argument('--start-maximized')
    options.add_argument('--disable-gpu')
    if os.name != 'nt':
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
    ua_major = chrome_major or 131
    options.add_argument(
        f'--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        f'AppleWebKit/537.36 (KHTML, like Gecko) '
        f'Chrome/{ua_major}.0.0.0 Safari/537.36'
    )
    return options


def _clear_uc_cache():
    """Xóa cache chromedriver của undetected_chromedriver khi Chrome vừa update gây lệch version."""
    appdata = os.environ.get('APPDATA') or os.path.expanduser('~')
    cache_dirs = [
        os.path.join(appdata, 'undetected_chromedriver'),
        os.path.join(os.path.expanduser('~'), 'appdata', 'roaming', 'undetected_chromedriver'),
        os.path.join(os.path.expanduser('~'), '.local', 'share', 'undetected_chromedriver'),
    ]
    for cdir in cache_dirs:
        if os.path.isdir(cdir):
            shutil.rmtree(cdir, ignore_errors=True)
            print(f"🧹 Đã xóa cache chromedriver cũ: {cdir}")


def _prepare_worker_driver_exe(profile_dir, chrome_major):
    """Trên Linux, mỗi worker dùng bản sao chromedriver riêng để tránh ghi đè binary đang chạy (gây segfault)."""
    if os.name == 'nt':
        return None
    cache_exe = os.path.join(os.path.expanduser('~'), '.local', 'share', 'undetected_chromedriver', 'undetected_chromedriver')
    if not os.path.isfile(cache_exe):
        patcher = uc.Patcher(version_main=chrome_major) if chrome_major else uc.Patcher()
        patcher.auto()
        cache_exe = patcher.executable_path
    worker_exe = os.path.join(profile_dir, 'chromedriver')
    shutil.copy2(cache_exe, worker_exe)
    os.chmod(worker_exe, 0o755)
    return worker_exe


def _create_chrome_driver(worker_id, profile_dir):
    """Tạo một instance uc.Chrome mới với profile riêng biệt, tự thích ứng khi Chrome update."""
    chrome_exe, chrome_major = _detect_chrome()

    def _spawn(use_version_main=True):
        uc_kwargs = {'options': _build_chrome_options(profile_dir, chrome_major)}
        if chrome_exe:
            uc_kwargs['browser_executable_path'] = chrome_exe
        if use_version_main and chrome_major:
            uc_kwargs['version_main'] = chrome_major
        worker_driver = _prepare_worker_driver_exe(profile_dir, chrome_major if use_version_main else None)
        if worker_driver:
            uc_kwargs['driver_executable_path'] = worker_driver
        return uc.Chrome(**uc_kwargs)

    with uc_spawn_lock:
        print(f"🆕 [Browser #{worker_id}] Khởi tạo Chrome (v{chrome_major or 'auto'})...")
        try:
            driver = _spawn(use_version_main=True)
        except Exception as first_err:
            print(f"⚠️ [Browser #{worker_id}] Lỗi khởi tạo ({first_err}), xóa cache chromedriver và thử lại...")
            _clear_uc_cache()
            try:
                driver = _spawn(use_version_main=True)
            except Exception:
                print(f"🔄 [Browser #{worker_id}] Thử khởi tạo ở chế độ auto-detect version...")
                driver = _spawn(use_version_main=False)

    print(f"🌐 [Browser #{worker_id}] Đang nạp cookie bảo mật Shopee...")
    driver.get('https://shopee.vn/')
    time.sleep(5)
    print(f"✅ [Browser #{worker_id}] Sẵn sàng!")
    return driver


def init_worker(worker_id):
    """Khởi tạo 1 worker trình duyệt với thư mục profile tạm riêng."""
    profile_dir = tempfile.mkdtemp(prefix=f'shopee_chrome_{worker_id}_')
    try:
        driver = _create_chrome_driver(worker_id, profile_dir)
        return {
            "id": worker_id,
            "driver": driver,
            "profile_dir": profile_dir,
            "current_spc_st": None,
        }
    except Exception:
        shutil.rmtree(profile_dir, ignore_errors=True)
        raise


def init_browser_pool():
    """Khởi tạo song song NUM_BROWSERS trình duyệt ở nền sau khi host đã mở."""
    def _boot_one(worker_id):
        try:
            worker = init_worker(worker_id)
            with workers_lock:
                all_workers.append(worker)
                pool_status["ready"] += 1
            driver_pool.put(worker)
        except Exception as e:
            print(f"❌ [Browser #{worker_id}] Khởi tạo thất bại: {e}")
            with workers_lock:
                pool_status["failed"] += 1

    print(f"🚀 Bắt đầu khởi tạo {NUM_BROWSERS} trình duyệt song song...")
    with ThreadPoolExecutor(max_workers=NUM_BROWSERS) as executor:
        executor.map(_boot_one, range(1, NUM_BROWSERS + 1))

    with workers_lock:
        pool_status["initializing"] = False
        ready = pool_status["ready"]
        failed = pool_status["failed"]
    print(f"🎉 Hoàn tất khởi tạo trình duyệt: {ready}/{NUM_BROWSERS} sẵn sàng ({failed} lỗi).\n")


def restart_worker(worker):
    """Restart riêng 1 worker bị WAF, xóa profile cũ và tạo profile mới."""
    worker_id = worker["id"]
    try:
        if worker.get("driver"):
            worker["driver"].quit()
    except Exception:
        pass
    old_dir = worker.get("profile_dir")
    if old_dir and os.path.exists(old_dir):
        shutil.rmtree(old_dir, ignore_errors=True)

    time.sleep(2)
    new_dir = tempfile.mkdtemp(prefix=f'shopee_chrome_{worker_id}_')
    worker["profile_dir"] = new_dir
    worker["current_spc_st"] = None
    worker["driver"] = _create_chrome_driver(worker_id, new_dir)


def clean_spc_st(spc_st):
    """Làm sạch và tự động loại bỏ prefix 'SPC_ST=' nếu người dùng dán cả chuỗi SPC_ST=..."""
    if not spc_st:
        return ''
    spc_st = str(spc_st).strip()
    if spc_st.startswith('SPC_ST='):
        spc_st = spc_st[7:].strip()
    elif 'SPC_ST=' in spc_st:
        match = re.search(r'SPC_ST=([^;]+)', spc_st)
        if match:
            spc_st = match.group(1).strip()
    return spc_st


def save_voucher_browser(worker, spc_st, voucher_code):
    """
    Inject cookie SPC_ST vào trình duyệt của worker rồi dùng fetch gọi API save_voucher của Shopee.
    """
    driver = worker["driver"]
    if spc_st != worker.get("current_spc_st"):
        inject_js = f'document.cookie = "SPC_ST={spc_st}; path=/; domain=.shopee.vn";'
        driver.execute_script(inject_js)
        worker["current_spc_st"] = spc_st

    driver.set_script_timeout(20)
    try:
        result = driver.execute_async_script(_SAVE_VOUCHER_JS, voucher_code)
    except Exception as e:
        result = {"error": "Script Timeout", "message": str(e)}
    return result


# ============================================================
# ROUTES
# ============================================================

@app.route('/')
def index():
    """Trang chủ - Giao diện lưu voucher"""
    return render_template_string(HTML_TEMPLATE)


@app.route('/api/status', methods=['GET'])
def api_status():
    """Trả về trạng thái pool 5 trình duyệt."""
    with workers_lock:
        return jsonify({
            "total": pool_status["total"],
            "ready": pool_status["ready"],
            "failed": pool_status["failed"],
            "initializing": pool_status["initializing"],
            "available": driver_pool.qsize(),
        })


@app.route('/api/save_voucher', methods=['POST'])
def api_save_voucher():
    """API lưu voucher cho 1 tài khoản (mượn 1 trình duyệt rảnh từ pool)"""
    data = request.get_json(silent=True) or {}
    voucher_code = str(data.get('voucher_code', '')).strip()
    spc_st = str(data.get('spc_st', '')).strip()

    if not voucher_code:
        return jsonify({"success": False, "error_msg": "Thiếu mã voucher"}), 400
    if not spc_st:
        return jsonify({"success": False, "error_msg": "Thiếu cookie SPC_ST"}), 400

    with workers_lock:
        no_browsers = pool_status["ready"] == 0 and not pool_status["initializing"]
    if no_browsers:
        return jsonify({"success": False, "error_msg": "Không có trình duyệt nào sẵn sàng"}), 503

    try:
        worker = driver_pool.get(timeout=90)
    except queue.Empty:
        return jsonify({"success": False, "error_msg": "Hết thời gian chờ trình duyệt rảnh"}), 503

    spc_st = clean_spc_st(spc_st)
    wid = worker["id"]

    try:
        print(f"👉 [Browser #{wid}] Đang save voucher [{voucher_code}]...")
        kq = save_voucher_browser(worker, spc_st, voucher_code)

        error_code_raw = kq.get("error_code") if isinstance(kq, dict) else None
        if error_code_raw in (90309999, 10013):
            print(f"⚠️ [Browser #{wid}] Lỗi WAF {error_code_raw}! Đang restart trình duyệt...")
            restart_worker(worker)
            kq = save_voucher_browser(worker, spc_st, voucher_code)
    finally:
        driver_pool.put(worker)

    error_code = kq.get("error_code", kq.get("error", "unknown")) if isinstance(kq, dict) else "unknown"
    error_msg = str(kq.get("error_msg", "")) if isinstance(kq, dict) else ""
    err_msg_lower = error_msg.lower()

    is_already_saved = any(k in err_msg_lower for k in [
        "bạn đã lưu voucher này", "đã có", "đã sở hữu", "already", "saved", "claimed", "bạn đã"
    ])

    if (isinstance(kq, dict) and error_code == 0) or is_already_saved:
        print(f"✅ [Browser #{wid}] {'Đã có trong ví' if is_already_saved else 'Thành công'}")
        return jsonify({
            "voucher_code": voucher_code,
            "success": True,
            "already_saved": is_already_saved,
            "error_code": 0 if not is_already_saved else error_code,
            "message": "Voucher đã có trong ví từ trước" if is_already_saved else "Lưu voucher thành công",
            "data": kq.get("data") if isinstance(kq, dict) else None,
            "raw_response": kq
        })
    else:
        print(f"❌ [Browser #{wid}] Lỗi {error_code}: {error_msg}")
        return jsonify({
            "voucher_code": voucher_code,
            "success": False,
            "error_code": error_code,
            "error_msg": error_msg,
            "raw_response": kq
        }), 200


# ============================================================
# MAIN
# ============================================================
if __name__ == '__main__':
    try:
        print("\n" + "=" * 60)
        print("🚀 Shopee Voucher Saver (Đa luồng 5 trình duyệt)")
        print("=" * 60)
        print()
        print("👉 Mở trình duyệt:  http://127.0.0.1:2008")
        print("⏳ Đang mở host trước, 5 trình duyệt sẽ chạy nền ngay sau đây...")
        print()
        print("=" * 60)

        # Bắt đầu khởi tạo 5 trình duyệt ở luồng nền, host mở ngay lập tức
        Thread(target=init_browser_pool, daemon=True).start()

        app.run(host='0.0.0.0', port=2008, threaded=True, use_reloader=False)
    except Exception as e:
        print(f"\n❌ Có lỗi xảy ra: {e}")
    finally:
        with workers_lock:
            workers_snapshot = list(all_workers)
        for w in workers_snapshot:
            try:
                if w.get("driver"):
                    w["driver"].quit()
            except Exception:
                pass
            pdir = w.get("profile_dir")
            if pdir and os.path.exists(pdir):
                shutil.rmtree(pdir, ignore_errors=True)
        if workers_snapshot:
            print(f"\n🗑️ Đã đóng {len(workers_snapshot)} trình duyệt và xóa profile tạm.")
