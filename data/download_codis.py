# -*- coding: utf-8 -*-
"""
download_codis.py — 下載臺北、臺中、高雄三個署屬氣象站 1977 年起的逐日觀測資料

功能：
    以「每個（站號, 年）一次請求」的方式，向中央氣象署 CODiS 網站查詢逐日資料，
    每筆只留下需要的欄位（日期、氣溫最高/最低/平均、日降水量、平均相對濕度，
    以及這幾個值在 CODiS 回應中對應的旗標欄位），存成 data/raw/<站號>_<年>.json。
    數值一律照 CODiS 回傳的原值保存（含特殊碼），清理與合併交給 build_csv.py。

資料來源：
    中央氣象署 CODiS 氣候觀測資料查詢服務
    https://codis.cwa.gov.tw/StationData
    （網頁背後使用的查詢接口：POST https://codis.cwa.gov.tw/api/station，type=report_month 回傳逐日資料）

站號對照：
    臺北 Taipei     466920 臺北（主站）；1992-02 ～ 1997-09 主站無資料，改用 466921 臺北(師院)
    臺中 Taichung   467490 臺中（全程同一站）
    高雄 Kaohsiung  467440 高雄（至 2022-01-24 撤站）；467441 高雄（2022-01-24 起，新址）

注意：
    這個接口是 CODiS 網頁自己使用的，不是官方公開 API。為了不造成網站負擔，
    本腳本不平行抓取，每次請求之間至少間隔 1 秒，失敗時重試最多 3 次且間隔逐次拉長。
    已存在的 raw 檔會跳過（可中斷後續抓）；只有「當年度」的檔每次都重抓。

用法：
    python data/download_codis.py            # 抓全部（已存在的檔跳過）
    python data/download_codis.py --force    # 全部重抓
"""

import argparse
import datetime as dt
import json
import os
import sys
import time

import requests

API_URL = "https://codis.cwa.gov.tw/api/station"
SOURCE_URL = "https://codis.cwa.gov.tw/StationData"
USER_AGENT = "Mozilla/5.0 (compatible; climate-data-downloader/1.0)"

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(HERE, "raw")

FIRST_YEAR = 1977
SLEEP_BETWEEN_REQUESTS = 1.5  # 秒，>= 1
RETRY_WAITS = [5, 15, 45]     # 第 1、2、3 次重試前等待的秒數

# (站號, 起年, 迄年)；迄年為 None 表示到當年度
STATION_YEARS = [
    ("466920", FIRST_YEAR, None),  # 臺北
    ("466921", 1992, 1997),        # 臺北(師院)，站期 1992-02-01 ～ 1997-09-01
    ("467490", FIRST_YEAR, None),  # 臺中
    ("467440", FIRST_YEAR, 2022),  # 高雄（舊址，2022-01-24 撤站）
    ("467441", 2022, None),        # 高雄（新址，2022-01-24 起）
]

# 要保留的欄位：輸出鍵名 -> (CODiS 群組, 欄位名)。旗標欄位為 欄位名 + "f"。
FIELDS = {
    "tmax": ("AirTemperature", "Maximum"),
    "tmin": ("AirTemperature", "Minimum"),
    "tmean": ("AirTemperature", "Mean"),
    "precip": ("Precipitation", "Accumulation"),
    "rh_mean": ("RelativeHumidity", "Mean"),
}


def build_form(station_id, start, end):
    """組出 CODiS 查詢表單。start、end 為 datetime.date，查詢 [start, end] 的逐日資料。"""
    return {
        "date": f"{start.isoformat()}T00:00:00.000+08:00",
        "type": "report_month",
        "stn_ID": station_id,
        "stn_type": "cwb",
        "more": "",
        "start": f"{start.isoformat()}T00:00:00",
        "end": f"{end.isoformat()}T00:00:00",
        "item": "",
    }


def fetch_year(session, station_id, year, today):
    """
    向 CODiS 請求某站某一年的逐日資料，回傳原始 JSON（dict）。
    當年度的迄日取今天。失敗時依 RETRY_WAITS 重試，最後仍失敗則丟出例外。
    """
    start = dt.date(year, 1, 1)
    end = min(dt.date(year, 12, 31), today)
    form = build_form(station_id, start, end)
    last_err = None
    for attempt in range(len(RETRY_WAITS) + 1):
        if attempt > 0:
            wait = RETRY_WAITS[attempt - 1]
            print(f"    重試 {attempt}/{len(RETRY_WAITS)}，等待 {wait} 秒（上次錯誤：{last_err}）")
            time.sleep(wait)
        try:
            resp = session.post(API_URL, data=form, timeout=60)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            payload = resp.json()
            if payload.get("code") != 200:
                raise RuntimeError(f"API code {payload.get('code')}: {payload.get('message')}")
            if not isinstance(payload.get("data"), list):
                raise RuntimeError("回應缺少 data 陣列")
            return payload
        except (requests.RequestException, ValueError, RuntimeError) as e:
            last_err = e
    raise RuntimeError(f"{station_id} {year} 下載失敗：{last_err}")


def slim_records(payload, station_id):
    """
    從 CODiS 原始回應中只取出需要的欄位，回傳 list[dict]。
    每筆包含 date（YYYY-MM-DD）、各數值原值、以及對應旗標（鍵名加 _f；CODiS 沒給就是 None）。
    """
    records = []
    for block in payload.get("data", []):
        if str(block.get("StationID", station_id)) != station_id:
            continue
        for day in block.get("dts", []) or []:
            rec = {"date": str(day.get("DataDate", ""))[:10]}
            for out_key, (group, field) in FIELDS.items():
                g = day.get(group) or {}
                rec[out_key] = g.get(field)
                rec[out_key + "_f"] = g.get(field + "f")
            records.append(rec)
    records.sort(key=lambda r: r["date"])
    return records


def raw_path(station_id, year):
    """回傳 data/raw/<站號>_<年>.json 的路徑。"""
    return os.path.join(RAW_DIR, f"{station_id}_{year}.json")


def main():
    """依 STATION_YEARS 逐一下載（站號, 年），已存在的檔跳過，當年度一律重抓。"""
    parser = argparse.ArgumentParser(description="下載 CODiS 三站逐日資料到 data/raw/")
    parser.add_argument("--force", action="store_true", help="忽略已存在的檔，全部重抓")
    args = parser.parse_args()

    os.makedirs(RAW_DIR, exist_ok=True)
    today = dt.date.today()
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Referer": SOURCE_URL})

    jobs = []
    for sid, y0, y1 in STATION_YEARS:
        for y in range(y0, (y1 or today.year) + 1):
            jobs.append((sid, y))

    failures = []
    n_req = 0
    for i, (sid, year) in enumerate(jobs, 1):
        path = raw_path(sid, year)
        if os.path.exists(path) and not args.force and year != today.year:
            continue
        if n_req > 0:
            time.sleep(SLEEP_BETWEEN_REQUESTS)
        n_req += 1
        print(f"[{i}/{len(jobs)}] {sid} {year} ...", flush=True)
        try:
            payload = fetch_year(session, sid, year, today)
        except RuntimeError as e:
            print(f"    失敗：{e}")
            failures.append((sid, year))
            continue
        records = slim_records(payload, sid)
        out = {
            "station_id": sid,
            "year": year,
            "source": SOURCE_URL,
            "api": API_URL,
            "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
            "api_count": (payload.get("metadata") or {}).get("count"),
            "n_records": len(records),
            "records": records,
        }
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
        print(f"    {len(records)} 筆", flush=True)

    print(f"完成：發出 {n_req} 次請求，失敗 {len(failures)} 個：{failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
