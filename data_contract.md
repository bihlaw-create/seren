# 資料契約（Data Contract）v1

此文件對齊 `Router -> RAG -> Turn Log` 的共用欄位，實作位於 `data_contract.py`。

## 1) Router 輸出契約

欄位：

- `primary_school`: canonical id
- `secondary_school`: canonical id（可空）
- `routing_reason`: 字串（<=120）
- `suggested_technique`: 字串（<=80）
- `phase`: `listening | exploring | action | closing`
- `clinical_task`: `assessment | formulation | intervention | relapse_prevention`
- `target`: `cognition | emotion | interpersonal | behavior | meaning`
- `depth`: `supportive | exploratory | interpretive`
- `search_query`: 字串（<=64）

`primary_school` / `secondary_school` canonical id：

`rogers, cbt, dbt, act, existential, psychodynamic, family_systems, rebt, behavioral, adlerian, horney, erikson, maslow, emdr_referral, kahneman`

## 2) 知識庫 Chunk Metadata 契約（Chroma）

必備欄位：

- `doc_id`
- `section`
- `subtopic`
- `school_id`（canonical id）
- `school`（目前同步存 canonical id，為相容舊查詢）
- `school_label`（原始學派字串，方便檢視）
- `master`
- `technique_type`
- `clinical_target`
- `depth_level`
- `when_to_use`
- `contraindication`
- `target_issues`
- `keywords`

## 3) Turn Log 路由欄位契約

`turn_logs/*.jsonl` 內 `router.school` 應為 canonical id。  
若路由無資料則記為 `"?"`。

## 4) 相容策略

- Query 優先用 `where={"school_id": ...}`。
- 若舊向量庫沒有 `school_id`，會 fallback 到無 filter 查詢，並在程式端用 `school/school_id` 做正規化比對。
