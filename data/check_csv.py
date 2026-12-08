# -*- coding: utf-8 -*-
"""
check_csv.py — 驗證 data/tw_daily_weather_1977_2026.csv（不連網、不修改資料）

結構性檢查（任一不過就 CHECK FAILED 並以非 0 結束）：
    1. 欄位名稱與順序 = date,city,station_id,tmax,tmin,tmean,precip,rh_mean
    2. city 只有 Taipei / Taichung / Kaohsiung 三種
    3. 沒有重複的 (date, city)
    4. 每個城市從 1977-01-01 起日期連續、不跳日，且三城迄日相同
    5. 數值欄可轉為數字；station_id 符合各城市的換站規則
資訊性輸出（不算失敗）：
    - tmin <= tmean <= tmax（容許 0.05）不成立的列
    - 每個城市每年有效 tmax 天數表、少於 355 天的（城市, 年）清單（最後一個不完整年度另外標示）
    - 每個城市各站號涵蓋的起迄日期

用法：
    python data/check_csv.py
"""

import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(HERE, "tw_daily_weather_1977_2026.csv")
COLUMNS = ["date", "city", "station_id", "tmax", "tmin", "tmean", "precip", "rh_mean"]
CITIES = ["Taipei", "Taichung", "Kaohsiung"]
NUM_COLS = ["tmax", "tmin", "tmean", "precip", "rh_mean"]
START = pd.Timestamp("1977-01-01")
KAOHSIUNG_SWITCH = pd.Timestamp("2022-01-24")
TOL = 0.05
MIN_DAYS = 355


def main():
    """執行所有檢查並列印結果；結構性檢查全過回傳 0，否則回傳 1。"""
    failures = []
    df = pd.read_csv(CSV, dtype={"station_id": str, "city": str, "date": str}, keep_default_na=True)
    print(f"檔案：{CSV}")
    print(f"總列數：{len(df)}")

    # 1. 欄位
    cols_ok = list(df.columns) == COLUMNS
    print(f"[1] 欄位與順序：{'OK' if cols_ok else 'FAIL'} {list(df.columns)}")
    if not cols_ok:
        failures.append("欄位名稱或順序不符")
        print(f"CHECK FAILED: {'; '.join(failures)}")
        return 1

    # 2. city
    cities = sorted(df["city"].dropna().unique())
    city_ok = set(cities) == set(CITIES) and df["city"].notna().all()
    print(f"[2] city 種類：{'OK' if city_ok else 'FAIL'} {cities}")
    if not city_ok:
        failures.append(f"city 種類不符：{cities}")

    # 3. 重複
    dup = df.duplicated(["date", "city"]).sum()
    print(f"[3] 重複 (date, city)：{'OK' if dup == 0 else 'FAIL'} {dup} 筆")
    if dup:
        failures.append(f"有 {dup} 筆重複 (date, city)")

    # 4. 日期連續
    try:
        df["date_ts"] = pd.to_datetime(df["date"], format="%Y-%m-%d")
    except (ValueError, TypeError) as e:
        failures.append(f"date 無法以 YYYY-MM-DD 解析：{e}")
        print(f"CHECK FAILED: {'; '.join(failures)}")
        return 1
    ends = {}
    print("[4] 日期連續性：")
    for c in CITIES:
        s = df.loc[df.city == c, "date_ts"].sort_values()
        if s.empty:
            failures.append(f"{c} 沒有資料")
            continue
        expected = pd.date_range(START, s.iloc[-1], freq="D")
        ok = s.iloc[0] == START and len(s) == len(expected) and (s.to_numpy() == expected.to_numpy()).all()
        ends[c] = s.iloc[-1]
        print(f"    {c:10s} {s.iloc[0].date()} ～ {s.iloc[-1].date()}  {len(s)} 列  {'OK' if ok else 'FAIL'}")
        if not ok:
            failures.append(f"{c} 日期不連續或起日不是 1977-01-01")
    if len(set(ends.values())) > 1:
        failures.append(f"三城迄日不同：{ends}")

    # 5. 數值欄與 station_id
    for v in NUM_COLS:
        conv = pd.to_numeric(df[v], errors="coerce")
        nbad = (conv.isna() & df[v].notna()).sum()
        if nbad:
            failures.append(f"{v} 有 {nbad} 個非數值")
        df[v] = conv
    allowed = {"Taipei": {"466920", "466921"}, "Taichung": {"467490"}}
    sid_bad = 0
    for c, ids in allowed.items():
        sid_bad += (~df.loc[df.city == c, "station_id"].isin(ids)).sum()
    ks = df[df.city == "Kaohsiung"]
    exp_ks = ks["date_ts"].lt(KAOHSIUNG_SWITCH).map({True: "467440", False: "467441"})
    sid_bad += (ks["station_id"] != exp_ks).sum()
    print(f"[5] 數值欄型別與 station_id 規則：{'OK' if sid_bad == 0 else 'FAIL'}（station_id 不符 {sid_bad} 列）")
    if sid_bad:
        failures.append(f"station_id 不符換站規則 {sid_bad} 列")

    # 資訊：tmin <= tmean <= tmax
    m = df[["tmin", "tmean", "tmax"]].notna().all(axis=1)
    bad_order = df[m & ((df.tmin > df.tmean + TOL) | (df.tmean > df.tmax + TOL) | (df.tmin > df.tmax + TOL))]
    print(f"[資訊] tmin <= tmean <= tmax（容許 {TOL}）不成立：{len(bad_order)} 列")
    if len(bad_order):
        print(bad_order[COLUMNS].to_string(index=False))

    # 資訊：缺測總覽
    print("[資訊] 各城市缺測天數：")
    for c in CITIES:
        sub = df[df.city == c]
        miss = ", ".join(f"{v} {sub[v].isna().sum()}" for v in NUM_COLS)
        print(f"    {c:10s} {len(sub)} 列；缺：{miss}")

    # 資訊：每年有效 tmax 天數
    df["year"] = df["date_ts"].dt.year
    table = df.groupby(["year", "city"])["tmax"].count().unstack("city")[CITIES]
    print("[資訊] 每個城市每年有效 tmax 天數：")
    print(table.to_string())
    last_year = df["year"].max()
    last_date = df["date_ts"].max()
    print(f"[資訊] 有效 tmax 天數 < {MIN_DAYS} 的（城市, 年）：")
    n_low = 0
    for y, row in table.iterrows():
        for c in CITIES:
            if row[c] < MIN_DAYS:
                n_low += 1
                note = f"（{y} 為不完整年度，資料到 {last_date.date()}，不算失敗）" if y == last_year else ""
                print(f"    ({c}, {y}) {row[c]} 天{note}")
    if n_low == 0:
        print("    無")

    # 資訊：各站號涵蓋期間
    print("[資訊] 各城市各站號涵蓋的起迄日期（列數 / 有效 tmax 天數）：")
    for c in CITIES:
        for sid, g in df[df.city == c].groupby("station_id"):
            print(f"    {c:10s} {sid}  {g.date_ts.min().date()} ～ {g.date_ts.max().date()}  "
                  f"{len(g)} 列 / {g.tmax.count()} 天")

    if failures:
        print(f"CHECK FAILED: {'; '.join(failures)}")
        return 1
    print("CHECK OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
