"""SQLite storage for ALPR vehicle entry/exit logs."""

import os
import sqlite3
from datetime import datetime
from typing import Dict, List

DB_PATH = os.path.join(os.path.dirname(__file__), "parking_alpr.db")


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS vehicle_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                plate_number TEXT NOT NULL,
                confidence REAL NOT NULL,
                infer_ms REAL NOT NULL
            )
            """
        )
        conn.commit()


def log_vehicle_event(vehicle_type: str, plate_number: str, confidence: float, infer_ms: float) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO vehicle_logs (timestamp, vehicle_type, plate_number, confidence, infer_ms) VALUES (?, ?, ?, ?, ?)",
            (ts, vehicle_type, plate_number, round(confidence, 3), round(infer_ms, 2)),
        )
        conn.commit()


def get_recent_events(limit: int = 15) -> List[Dict]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, timestamp, vehicle_type, plate_number, confidence, infer_ms FROM vehicle_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
