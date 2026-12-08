# 臺北、臺中、高雄逐日氣象資料（1977-01-01 ～ 2026-12-07）

## 資料來源
- 中央氣象署 CODiS 氣候觀測資料查詢服務：https://codis.cwa.gov.tw/StationData
- 下載日期：2026-12-08（以網頁背後的查詢接口 `POST https://codis.cwa.gov.tw/api/station`、`type=report_month` 取得逐日資料；此接口不是官方公開 API，下載腳本每次請求間隔 1.5 秒、不平行）
- 全部數值都是 CODiS 實測值，沒有內插、補值，也沒有用鄰近日或鄰近站去補個別缺漏的日子。唯一的換站接續：臺北主站 466920 在 1992-02～1997-08 整段沒有資料，這段改用 466921 臺北(師院) 的實測值，並在 station_id 欄標明。

## 站號與換站
| 城市 | 站號 | 使用期間（本 CSV 內） | 說明 |
|---|---|---|---|
| Taipei | 466920 臺北 | 1977-01-01 ～ 1992-01-31、1997-09-01 ～ 2026-12-07 | 主站 |
| Taipei | 466921 臺北(師院) | 1992-02-01 ～ 1997-08-31 | 主站在這段期間 CODiS 無資料（null），改用師院站 |
| Taichung | 467490 臺中 | 全程 | 同一站 |
| Kaohsiung | 467440 高雄 | 1977-01-01 ～ 2022-01-23 | 2022-01-24 撤站 |
| Kaohsiung | 467441 高雄 | 2022-01-24 ～ 2026-12-07 | 新址 |

合併規則：Taipei 某天 466920 有有效 tmax 就用 466920，否則用 466921；Kaohsiung 日期 < 2022-01-24 用 467440，其後用 467441。每列的 `station_id` 記錄該列實際來源站號。

注意：換站會造成不連續。高雄 2022 年換站後，年平均 tmin 由 23.34 °C（2017–2021）降為 21.26 °C（2022–2026），同期臺北、臺中的 tmin 幾乎不變，可見主要是新站址的影響；年 tmin ≥ 25 °C 日數也在 2022 年明顯下降。tmax 的差異較小（29.36 → 29.68 °C）。

## 檔案
- `tw_daily_weather_1977_2026.csv`：合併後的資料（UTF-8）
- `raw/<站號>_<年>.json`：每個（站號, 年）一次請求，只留需要欄位的原始值（含特殊碼與旗標）
- `download_codis.py`：下載（連網）
- `build_csv.py`：從 `raw/` 重建 CSV（不連網）
- `check_csv.py`：驗證 CSV（不連網）

## 欄位
| 欄位 | 說明 | 單位 | CODiS 原欄位 |
|---|---|---|---|
| date | 日期 YYYY-MM-DD | | DataDate |
| city | Taipei / Taichung / Kaohsiung | | |
| station_id | 該列資料實際來源站號（字串） | | |
| tmax | 日最高氣溫 | °C | AirTemperature.Maximum |
| tmin | 日最低氣溫 | °C | AirTemperature.Minimum |
| tmean | 日平均氣溫 | °C | AirTemperature.Mean |
| precip | 日降水量 | mm | Precipitation.Accumulation |
| rh_mean | 日平均相對濕度 | % | RelativeHumidity.Mean |

讀檔建議：`pd.read_csv(path, dtype={"station_id": str}, parse_dates=["date"])`。

## 缺測與特殊值處理（實際在 raw 裡看到的值）
| 變數 | 原值 | 次數（五站合計） | 意義 | 處理 |
|---|---|---|---|---|
| 全部 | null | 各 1096 | 該日無資料（主要是 466920 在 1992-02～1997-08，及 466921 站期外） | 空值 |
| precip | -9.8 | 3416 | 雨跡 T | 0.0 |
| tmin | -99.5 | 1（466920, 2024-08-09） | 特殊碼（CODiS 前端：< -90 且末位 5 = 故障 X） | 空值 |
| rh_mean | -9995 | 2（466920, 2019-11-23 起） | 特殊碼（故障 X） | 空值 |

- 規則依 CODiS 網頁前端的特殊值對照（降水 -9.8 雨跡、-9.5 故障；任何變數 < -90 依末位數為故障/不明/累積於後）。本次資料中沒有出現 -9.5、-9991、-9996、-9997、-9999，但程式仍會把它們轉成空值。
- 氣溫 -5～45 °C 以外、非特殊碼的值：沒有。rh_mean 0～100 以外：沒有。tmin ≤ tmean ≤ tmax 全部成立。
- 旗標欄位（`Meanf`、`Accumulationf` 等，`Maximumf`/`Minimumf` 一律為 null）：實測意義是「該日統計缺少的觀測時數」，整天無資料時為 24 且數值為 null。CODiS 網頁只把旗標 > 0 的值加註「*」顯示、不刪除，本資料同樣保留這些數值。旗標 > 0 且數值存在的情況：467440 的 rh_mean（1977-01-01～1980-12-31，1461 天，旗標 14）與 tmean（1977-01-01～1977-04-30，120 天，旗標 14），以及各站零星 1～5 小時（tmean 11 天、precip 11 天、rh_mean 1 天）。

## 每城市列數與缺測天數
| 城市 | 列數 | tmax 缺 | tmin 缺 | tmean 缺 | precip 缺 | rh_mean 缺 |
|---|---|---|---|---|---|---|
| Taipei | 18238 | 0 | 1 | 0 | 0 | 2 |
| Taichung | 18238 | 0 | 0 | 0 | 0 | 0 |
| Kaohsiung | 18238 | 0 | 0 | 0 | 0 | 0 |

最後日期 2026-12-07 是三站都有資料的最後一天；2026 年只有 341 天，為不完整年度。

## 重新產生
```bash
python data/download_codis.py   # 連網下載到 data/raw/（已存在的檔跳過，當年度每次重抓；--force 全部重抓）
python data/build_csv.py        # 不連網，從 data/raw/ 重建 CSV，並列印特殊值統計
python data/check_csv.py        # 不連網，驗證 CSV，最後應印出 CHECK OK
```
需要 Python 3、requests（只有下載需要）、pandas、numpy。
