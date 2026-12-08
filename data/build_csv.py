# -*- coding: utf-8 -*-
"""
build_csv.py — 把 data/raw/ 裡的 CODiS 逐日資料合併成一份乾淨的 CSV（不連網）

輸入：data/raw/<站號>_<年>.json（由 download_codis.py 產生，數值為 CODiS 原值）
輸出：data/tw_daily_weather_1977_2026.csv
欄位（順序固定）：date,city,station_id,tmax,tmin,tmean,precip,rh_mean

資料來源：中央氣象署 CODiS 氣候觀測資料查詢服務 https://codis.cwa.gov.tw/StationData

缺測與特殊值處理（依 CODiS 網頁前端 global.js 的 SpecialVal 規則，並以實際資料統計確認）：
    - null / 空字串 / 非數值          -> 空值
    - 降水 -9.8（雨跡 T）            -> 0.0
    - 降水 -9.5（故障 X）            -> 空值
    - 任何變數 < -90 的特殊碼（如 -9991、-9995、-9996、-9997、-9999，
      前端依末位數顯示為 X 故障 / & 累積於後 / / 不明）    -> 空值
    - 其他負的降水值                 -> 空值（並列印出來）
    - 氣溫落在 -5～45 °C 以外、但不是特殊碼的值：保留，並列印出來供人工確認
    - 以 f 結尾的旗標欄位（Meanf、Accumulationf…）：實測為「該日統計缺少的觀測時數」
      （整天沒資料時 = 24 且數值為 null）。CODiS 網頁只把 f > 0 的值加註 * 顯示、不刪值，
      本腳本同樣不依旗標刪值（數值本身是 null 或特殊碼時才變空值），只統計次數。
    不內插、不補值、不用鄰近日或鄰近站去補個別缺漏日；臺北主站整段無資料的期間
    （1992-02～1997-08）改用 466921 臺北(師院) 實測值，並在 station_id 標明。

換站合併規則：
    - Taipei：某天 466920 有有效 tmax 就用 466920，否則若 466921 該天有有效 tmax 就用 466921；
      兩站都沒有有效 tmax 時，用該天有紀錄的那站（優先 466920），都沒有就留空（station_id 記 466920）。
    - Taichung：全程 467490。
    - Kaohsiung：日期 < 2022-01-24 用 467440，>= 2022-01-24 用 467441。
    - 每個城市從 1977-01-01 到「三個城市都有有效 tmax 的最後一天」每個日曆日一列。

用法：
    python data/build_csv.py
"""

import collections
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(HERE, "raw")
OUT_CSV = os.path.join(HERE, "tw_daily_weather_1977_2026.csv")

START_DATE = pd.Timestamp("1977-01-01")
KAOHSIUNG_SWITCH = pd.Timestamp("2022-01-24")
COLUMNS = ["date", "city", "station_id", "tmax", "tmin", "tmean", "precip", "rh_mean"]
VARS = ["tmax", "tmin", "tmean", "precip", "rh_mean"]
TEMP_VARS = ["tmax", "tmin", "tmean"]

PRECIP_TRACE = -9.8   # 雨跡 T
PRECIP_FAULT = -9.5   # 故障 X


def to_number(v):
    """把原值轉成 float；None、空字串、無法轉換者回傳 None。"""
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(x):
        return None
    return x


def clean_value(var, raw, log):
    """
    依變數種類清理單一原值，回傳 float 或 NaN。
    log 是 dict：記錄每種被轉換的特殊值（var, 原值, 處理方式）出現次數。
    """
    if raw is None or raw == "":
        log[(var, "null", "-> 空值")] += 1
        return np.nan
    x = to_number(raw)
    if x is None:
        log[(var, repr(raw), "非數值 -> 空值")] += 1
        return np.nan
    if var == "precip":
        if abs(x - PRECIP_TRACE) < 1e-9:
            log[(var, raw, "雨跡 T -> 0.0")] += 1
            return 0.0
        if abs(x - PRECIP_FAULT) < 1e-9:
            log[(var, raw, "故障 X -> 空值")] += 1
            return np.nan
        if x < 0:
            log[(var, raw, "負值特殊碼 -> 空值")] += 1
            return np.nan
        return x
    if x < -90:
        log[(var, raw, "特殊碼(<-90) -> 空值")] += 1
        return np.nan
    return x


def load_station(station_id, log, flag_log):
    """讀入某站所有 raw 檔，回傳以日期為 index、欄位為 VARS 的 DataFrame（已清理）。"""
    rows = []
    for path in sorted(glob.glob(os.path.join(RAW_DIR, f"{station_id}_*.json"))):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        for r in d["records"]:
            row = {"date": r["date"]}
            for v in VARS:
                row[v] = clean_value(v, r.get(v), log)
                fl = r.get(v + "_f")
                flag_log[(station_id, v, fl if fl in (None, 0) else ">0")] += 1
            rows.append(row)
    if not rows:
        return pd.DataFrame(columns=VARS, index=pd.DatetimeIndex([], name="date"))
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.drop_duplicates("date", keep="last").set_index("date").sort_index()
    return df[VARS].astype(float)


def last_valid_tmax(df):
    """回傳 df 中最後一個有有效 tmax 的日期（沒有則 None）。"""
    s = df["tmax"].dropna()
    return s.index.max() if len(s) else None


def build():
    """讀 raw、清理、依換站規則合併，寫出 CSV，並列印特殊值統計與範圍檢查結果。"""
    log = collections.Counter()
    flag_log = collections.Counter()
    st = {sid: load_station(sid, log, flag_log)
          for sid in ["466920", "466921", "467490", "467440", "467441"]}
    for sid, df in st.items():
        if df.empty:
            print(f"錯誤：data/raw/ 沒有 {sid} 的資料，請先執行 download_codis.py")
            return 1

    # --- 合併各城市（先到各自最後一天，再統一截到三城都有資料的最後一天）
    tp_a, tp_b = st["466920"], st["466921"]
    tp_dates = tp_a.index.union(tp_b.index)
    tp = pd.DataFrame(index=tp_dates, columns=VARS, dtype=float)
    tp_sid = pd.Series("466920", index=tp_dates)
    a = tp_a.reindex(tp_dates)
    b = tp_b.reindex(tp_dates)
    a_has = tp_dates.isin(tp_a.index)
    b_has = tp_dates.isin(tp_b.index)
    use_a = a["tmax"].notna().to_numpy()
    use_b = (~use_a) & b["tmax"].notna().to_numpy()
    rest = (~use_a) & (~use_b)
    use_a = use_a | (rest & a_has)
    use_b = use_b | (rest & ~a_has & b_has)
    tp.loc[use_a, VARS] = a.loc[use_a, VARS].to_numpy()
    tp.loc[use_b, VARS] = b.loc[use_b, VARS].to_numpy()
    tp_sid[use_b] = "466921"

    tc = st["467490"].copy()
    tc_sid = pd.Series("467490", index=tc.index)

    ks_old = st["467440"][st["467440"].index < KAOHSIUNG_SWITCH]
    ks_new = st["467441"][st["467441"].index >= KAOHSIUNG_SWITCH]
    ks = pd.concat([ks_old, ks_new]).sort_index()
    ks_sid = pd.Series(np.where(ks.index < KAOHSIUNG_SWITCH, "467440", "467441"), index=ks.index)

    cities = {"Taipei": (tp, tp_sid), "Taichung": (tc, tc_sid), "Kaohsiung": (ks, ks_sid)}
    end_date = min(last_valid_tmax(df) for df, _ in cities.values())
    full = pd.date_range(START_DATE, end_date, freq="D")

    parts = []
    for city, (df, sid) in cities.items():
        df = df.reindex(full)
        sid = sid.reindex(full)
        if city == "Taipei":
            default_sid = pd.Series("466920", index=full)
        elif city == "Taichung":
            default_sid = pd.Series("467490", index=full)
        else:
            default_sid = pd.Series(np.where(full < KAOHSIUNG_SWITCH, "467440", "467441"), index=full)
        sid = sid.fillna(default_sid)
        out = pd.DataFrame({
            "date": full.strftime("%Y-%m-%d"),
            "city": city,
            "station_id": sid.to_numpy(),
        })
        for v in VARS:
            out[v] = df[v].to_numpy()
        parts.append(out)
    res = pd.concat(parts, ignore_index=True)[COLUMNS]

    # --- 範圍檢查（只列印，不改值）
    print("=== 氣溫合理範圍檢查（-5～45 °C 以外，非特殊碼，保留原值）===")
    n_out = 0
    for v in TEMP_VARS:
        bad = res[(res[v] < -5) | (res[v] > 45)]
        for _, r in bad.iterrows():
            print(f"  {r['city']} {r['date']} {r['station_id']} {v}={r[v]}")
            n_out += 1
    if n_out == 0:
        print("  無")
    bad_rh = res[(res["rh_mean"] < 0) | (res["rh_mean"] > 100)]
    print(f"=== rh_mean 0～100 以外：{len(bad_rh)} 筆 ===")
    for _, r in bad_rh.iterrows():
        print(f"  {r['city']} {r['date']} {r['station_id']} rh_mean={r['rh_mean']}")

    print("=== 原始資料特殊值統計（全部五站、全部年份的 raw 檔）===")
    for (v, raw, how), n in sorted(log.items(), key=lambda t: (t[0][0], str(t[0][1]))):
        print(f"  {v:8s} 原值 {str(raw):>8s}  {how:22s} {n} 次")
    print("=== 旗標欄位統計（各站各變數的 *_f 值：None / 0 / >0）===")
    for k, n in sorted(flag_log.items(), key=lambda t: tuple(map(str, t[0]))):
        if n:
            print(f"  {k[0]} {k[1]:8s} flag={k[2]!s:6s} {n}")

    res.to_csv(OUT_CSV, index=False, encoding="utf-8", na_rep="")
    print(f"已寫出 {OUT_CSV}：{len(res)} 列，日期 {full[0].date()} ～ {full[-1].date()}")
    for city in cities:
        sub = res[res.city == city]
        print(f"  {city:10s} {len(sub)} 列，tmax 缺 {sub.tmax.isna().sum()} 天，"
              f"tmin 缺 {sub.tmin.isna().sum()}，tmean 缺 {sub.tmean.isna().sum()}，"
              f"precip 缺 {sub.precip.isna().sum()}，rh_mean 缺 {sub.rh_mean.isna().sum()}")
    return 0


if __name__ == "__main__":
    sys.exit(build())
