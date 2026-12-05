# Story Studio Implementation Plan

> **For agentic workers:** Use executing-plans for inline execution or subagent-driven-development for delegated execution. Track each step with the checkboxes below.

**Goal:** Người viết có thể tạo, kiểm tra và duyệt một truyện nguyên bản từ brief trên dashboard, sau đó đánh giá giá trị của retrieval bằng thử nghiệm có đối chứng.

**Architecture:** API và UI hiện tại giao tiếp với worker qua hàng đợi SQLite bền vững. LangGraph điều phối workflow và tạm dừng khi chờ người duyệt. Audit nghiệp vụ, checkpoint và trace phục vụ ba nhu cầu riêng.

**Tech Stack:** FastAPI, SQLAlchemy, SQLite, Python 3.11 worker, LangGraph, NumPy, OpenTelemetry, Phoenix, React/TypeScript, TanStack Query, pytest và Playwright.

**Spec:** [Đặc tả Story Studio](../specs/2026-12-05-facebook-story-rag-design.md) · [Sơ đồ](../specs/facebook-story-rag-architecture.html)

## Global Constraints

- Backend hiện tại hỗ trợ Python 3.9. Chỉ worker riêng yêu cầu Python 3.11 và import LangGraph.
- Giao diện người dùng là /story-studio. Mọi thao tác tạo index, viết, sửa và duyệt đều thực hiện được trên web.
- Tối đa 3 thủ pháp, 3 hook cho một dàn ý, 2 tóm tắt nguồn cho QA, 3 lỗi QA và 1 lượt sửa tự động mỗi run.
- SQLite ứng dụng giữ audit cùng trạng thái. Checkpointer và Phoenix dùng DB riêng. Token thiếu là unknown.
- Thử nghiệm gồm 10 brief, hai nhánh và cùng điều kiện sinh. V1 kết thúc ở bản nháp được duyệt và báo cáo.

## Review Focus

| Điều kiện | Hành vi mong đợi | Task |
|---|---|---|
| Crash giữa lúc provider nhận request và lúc lưu kết quả | Attempt unknown, retry rõ ràng, không tự tính lại usage | 2, 4 |
| Một truyện xuất hiện ở hai ngôn ngữ hoặc chỉ có phần 2 | Giữ nhóm nguồn, phân biệt dữ liệu mở bài với đoạn giữa | 3 |
| Đổi embedding model khi còn run đang dở | Run dùng index_version đã ghim | 3, 4 |
| Hai tab duyệt hai revision hoặc gửi lại sau timeout | Chỉ ghi một quyết định hợp lệ | 1, 5, 6 |
| Logger cũ in trực tiếp prompt tới stderr khi benchmark | Dữ liệu đánh dấu bí mật không xuất hiện ở bất cứ sink nào | 2, 7 |

## Thứ tự giao hàng và cách chạy

1 → 2 → 3 → 4 → 5 → 6 cho đường chạy sản phẩm. Task 7 sử dụng cùng đường chạy và provider instrumentation để đánh giá. Mỗi task chốt bằng một commit riêng chỉ chứa các file trong phạm vi task. Các lệnh chạy từ root, trừ khi có chỉ dẫn khác. Mọi DB của test nằm trong thư mục tạm. Khai báo helper/fixture được dùng trong ví dụ ngay trong file test tương ứng.

### Task 1 — Hợp đồng dữ liệu và audit nguyên tử

**Files:** sửa `app/db/models.py`, `app/db/migrations.py`; tạo `app/services/story_studio_store.py`, `tests/db/test_story_studio_store.py`. Dùng quy trình backup/migration hiện có, kế tiếp revision 12 tại thời điểm viết plan.

**Interface:** Store nhận SQLAlchemy session. `create_run(request_id, payload, index_version)` trả run. `review(run_id, draft_version, decision, note, request_id)` trả kết quả đã lưu hoặc báo xung đột.

- [ ] Viết test trên DB cũ và DB mới. Test lại cùng request_id, payload khác, revision cũ, audit insert bị lỗi và hai session cùng duyệt. Ví dụ
  ```python
  first = store.create_run("r1", brief, "idx1")
  assert store.create_run("r1", brief, "idx1").id == first.id
  with pytest.raises(Conflict):
      store.create_run("r1", dict(brief, target_words=900), "idx1")
  ```
- [ ] Chạy `uv run pytest tests/db/test_story_studio_store.py -q` và xác nhận thiếu model/store.
- [ ] Tạo bảng run, draft_revision, operation, provider_attempt, audit_event, work_item, index_build, index_entry và cấu hình Studio. Dùng unique (run_id, version), unique request_id theo loại thao tác, dấu vân tay payload, trạng thái lease và khóa duy nhất cho một kết quả logic. Dùng UPDATE có điều kiện `WHERE id=:id AND draft_version=:version AND status='awaiting_review'`, kiểm tra rowcount rồi ghi audit trong cùng transaction.
- [ ] Chạy lại test cùng `uv run pytest tests/db/test_migrations.py -q`. Kiểm tra rollback giữ nguyên version và audit. Commit `feat: persist Story Studio runs and decisions`.

### Task 2 — Runtime worker, provider và telemetry

**Files:** tạo `studio_worker/pyproject.toml`, `studio_worker/uv.lock`, `studio_worker/__init__.py`, `studio_worker/providers.py`, `studio_worker/telemetry.py`, `studio_worker/tests/test_providers.py`; kiểm tra `app/services/ai_client_factory.py`, `app/integrations/ai/openai_compatible.py` và `app/domain/story_agent.py`.

**Interface:** `generate(step, messages, account_id, budget, operation_id)` trả text, finish_reason, usage và attempt_id. `embed(texts, model, account_id)` trả vector theo thứ tự input. Dùng fake cho cả hai trong CI.

- [ ] Viết test cho missing usage, provider từ chối embedding, timeout, cắt output và exporter hỏng. Đưa chuỗi canary vào prompt/header và kiểm tra cả log, console và span.
  ```python
  assert result.usage is None
  assert "secret-canary" not in caplog.text + capsys.readouterr().err
  assert [s.name for s in exporter.get_finished_spans()].count("model.call") == 1
  ```
- [ ] Khai báo môi trường worker Python 3.11 phụ thuộc project gốc bằng uv local path, SQLite saver, NumPy, OTLP exporter và pytest dev. Phoenix server chạy riêng. Chạy `uv run --project studio_worker python -m pytest studio_worker/tests/test_providers.py -q` trước khi thêm adapter.
- [ ] Tái sử dụng account factory và đường `chat_with_meta` nơi tương thích, giữ nguyên hợp đồng caller cũ. Cài adapter embedding theo cấu hình provider và kiểm tra số lượng, chiều, giá trị hữu hạn. Chỉ một tầng sở hữu accounting cho từng outbound call thực tế. Lưu attempt trước khi gửi và kết quả sau khi nhận. Dùng log JSON xoay vòng, batch OTLP có timeout, metadata allowlist. Thay đường print/log payload thô được sử dụng bởi Studio hoặc benchmark bằng metadata an toàn.
- [ ] Chạy lại test, kiểm tra capsys cả out/err và serialize toàn bộ span attributes. Chạy regression test client hiện có. Commit `feat: instrument Studio model and embedding calls`.

### Task 3 — Xây và tìm kiếm chỉ mục có phiên bản

**Files:** tạo `studio_worker/indexing.py`, `studio_worker/retrieval.py`, `studio_worker/tests/test_retrieval.py`. Đọc cấu trúc nguồn ở `app/services/pattern_collection_service.py` và `app/domain/pattern_analyzer.py`.

**Interface:** `build_index(build_id)` lưu version rồi activate. `retrieve(brief, index_version, limit=3)` trả danh sách ID, score, mô tả thủ pháp. `nearest_sources(draft, index_version, limit=2)` trả source ID, version và tóm tắt.

- [ ] Dựng fixture có bài đủ, bài chỉ có tiêu đề, “Part 2”, bản dịch và bài trùng. Cho fake embedding vector nhỏ có thứ tự cosine biết trước. Kiểm tra
  ```python
  assert [hit.id for hit in retrieve(brief, "v1")] == ["habit", "clue"]
  assert active_version() == "v1"  # sau khi fake provider làm build v2 lỗi
  ```
- [ ] Chạy `uv run --project studio_worker python -m pytest studio_worker/tests/test_retrieval.py -q` để xác nhận thất bại.
- [ ] Chụp hash/version nguồn. Gom trùng chính xác bằng hash, dùng tóm tắt đa ngôn ngữ để đề xuất cặp dịch, so chuỗi biến cố trước khi gộp. Lưu group ID và evidence. Tổng hợp thẻ từ nhiều nhóm độc lập, loại tên riêng và tình tiết đặc trưng trước khi cấp cho Writer. Tách tập thẻ khỏi tập tóm tắt nguồn. Lưu BLOB float32 chuẩn hóa, loại vector zero/NaN, giữ version cũ cho run đang dở.
- [ ] Kiểm tra thứ tự top-k trên fixture bằng `scores = matrix @ normalized_query`, giới hạn theo số mục có sẵn và khử trùng thẻ. Test rollback activation khi chỉ một tập build thành công, embedding sai chiều và không có kết quả. Chạy lại suite rồi commit `feat: index narrative techniques and retrieve source evidence`.

### Task 4 — Graph sinh, kiểm và sửa truyện

**Files:** tạo `studio_worker/graph.py`, `studio_worker/writer.py`, `studio_worker/qa.py`, `studio_worker/worker.py`, `studio_worker/tests/test_graph.py`. Dùng store, adapter và retriever ở task 1–3.

**Interface:** `process_work_item(item_id)` claim lease, gọi graph theo thread_id=run_id. Resume review qua durable work item. Node đọc/ghi artifact theo khóa (run, revision, step, iteration), checkpoint chỉ giữ tham chiếu.

- [ ] Fake QA trả lỗi hai lần. Test hook QA chỉ được nhận hook, kiểm nguồn chỉ nhận tối đa hai tóm tắt, sửa đúng đoạn, hết ngân sách sửa thì tới awaiting_review. Test restart tại interrupt, resume approve và human revise.
  ```python
  assert run.status == "awaiting_review"
  assert calls.count("auto_revise") == 1
  assert len(saved_outline.hooks) == 3
  ```
- [ ] Chạy `uv run --project studio_worker python -m pytest studio_worker/tests/test_graph.py -q` trước khi tạo graph.
- [ ] Nối retrieve → outline/hooks → draft → nearest_sources → hook_qa → story_qa → repair hoặc interrupt. Điều kiện sửa là lỗi cụ thể và auto_revisions < 1. Sau repair quay lại nearest_sources. Node duyệt xử lý kết quả resume ở bước riêng, giữ interrupt thuần để khi node chạy lại không ghi thêm bản nháp. Lưu hook chọn và lý do; tách phần gốc khỏi prompt Writer. Truncate/invalid JSON chuyển lỗi rõ ràng tới run.
- [ ] Dùng lease heartbeat, kiểm tra quyền sở hữu trước khi finalize. Test crash sau artifact commit nhưng trước checkpoint (tái sử dụng artifact), crash sau outbound chưa có kết quả (unknown, chờ retry), index mới được kích hoạt giữa chừng (dùng bản ghim). Kiểm tra lỗi audit rollback và restart không tính lại token.
- [ ] Chạy lại suite. Commit `feat: orchestrate durable drafting and QA with LangGraph`.

### Task 5 — API, cấu hình và khởi động local

**Files:** tạo `app/api/routes/story_studio.py`, `app/api/story_studio_schemas.py`, `tests/api/test_story_studio.py`; sửa `app/api/main.py`, `dev.sh`, `dev.bat`. Đọc error envelope của main và các route jobs hiện có trước khi nối.

**Interface:** triển khai bảng endpoint tại mục 4 của spec. Run detail gồm id, status, step, draft_version, revisions, qa, source_matches, usage, trace_id, retryable và error_code. Status trả worker_ready, active_index_version, build_id, settings và khả năng embedding.

- [ ] Viết API test qua TestClient, dùng worker heartbeat giả, store SQLite tạm. Kiểm tra cuộc gọi lặp khi mất response và hai quyết định đồng thời.
  ```python
  created = client.post("/api/story-studio/runs", json=payload)
  assert created.status_code == 202
  assert client.post("/api/story-studio/runs", json=payload).json()["id"] == created.json()["id"]
  ```
- [ ] Chạy `uv run pytest tests/api/test_story_studio.py -q`. Thêm schemas/route, đăng ký trước catch-all của SPA. Khi retry hoặc revise, enqueue cùng transaction với cập nhật trạng thái. Phân biệt 422 brief sai, 409 stale/missing index, 503 worker offline. Trả metadata cấu hình đã lọc, chỉ tham chiếu account ID.
- [ ] Bổ sung khởi chạy và cleanup worker với `uv run --project studio_worker python -m studio_worker.worker` từ root trong hai script dev. Chạy migration hoàn tất trước khi worker claim việc. Khi worker lỗi, app thông thường vẫn khởi động được và Studio giải thích tình trạng. Kiểm tra môi trường backend không import LangGraph.
- [ ] Chạy lại test, kiểm tra một lượt index giả qua HTTP tới worker thật với fake provider. Commit `feat: expose Studio workflow and readiness APIs`.

### Task 6 — Màn Story Studio

**Files:** tạo `frontend/src/pages/StoryStudio/index.tsx`, `frontend/src/pages/StoryStudio/RunReview.tsx`, `frontend/src/api/storyStudio.ts`, `frontend/e2e/story-studio.spec.ts`; sửa `frontend/src/App.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/components/Layout.tsx`. Dùng lại client, form controls và timeline hiện có.

**Interface:** TanStack Query dùng contract task 5. URL `/story-studio?run=<id>` mở lại một run. Chỉ polling run/build đang chạy. Nút submit giữ request_id qua lần gửi lại; review mang draft_version đã hiển thị.

- [ ] Viết Playwright fixture mock HTTP cho trạng thái fresh → build → ready → running → awaiting_review. Bao phủ save settings, chọn account/model, nhập ý tưởng/ngôn ngữ/độ dài, reload từ URL, sửa có ghi chú, stale version và duyệt.
  ```typescript
  await page.getByRole('button', { name: 'Approve draft' }).click()
  await expect(page.getByRole('status')).toContainText('Approved')
  ```
- [ ] Chạy từ frontend: `pnpm exec playwright test story-studio.spec.ts`; xác nhận thiếu route. Thêm route/sidebar và form theo ngôn ngữ giao diện hiện có. Nối nút lập index, lỗi có thể retry, lịch sử phân trang và timeline vào dữ liệu API thật.
- [ ] Dựng reader/QA panel cho desktop, thứ tự reader → QA trên mobile; hiển thị bằng chứng vị trí, lịch sử revision, nguồn và chi tiết token/trace. Khi API trả 409, tải version mới và yêu cầu người dùng đọc trước khi duyệt. Với approve giữ nguyên bản đã đọc cho đến khi server xác nhận.
- [ ] Chạy E2E ở 1440px và 390px, `pnpm build` và smoke với worker fake provider thật qua HTTP. Commit `feat: add web-based Story Studio review workflow`.

### Task 7 — Đánh giá retrieval, QA, đối chứng và chi phí

**Files:** tạo `studio_worker/evaluation.py`, `studio_worker/tests/test_evaluation.py`, `frontend/src/pages/StoryStudio/Experiment.tsx`, `frontend/e2e/story-studio-experiment.spec.ts`; mở rộng route Studio, API client, schema DB và `app/domain/story_agent.py` cho brief đối chứng tùy chọn. Bổ sung migration kế tiếp cho experiment/case/blind_vote.

**Interface:** Studio gọi POST /experiments để lưu bộ brief và tạo nhánh A/B; GET /experiments/{id} trả các cặp ẩn danh và tiến độ; POST /experiments/{id}/votes ghi điểm theo giai đoạn; GET /experiments/{id}/report trả tổng hợp khi đã chấm. Các endpoint dùng chung prefix và idempotency như spec. Lưu mapping nhánh ở backend.

- [ ] Viết fixture hai case, một hòa, một thiếu usage, một lần sửa, một nhánh không được duyệt. Kiểm tra DTO đọc mù không lộ trace/model/nhánh và không trả phần kết trước khi chấm hook.
  ```python
  assert report["hit_at_3"] == 0.5
  assert report["branches"]["baseline"]["tokens_per_approved"] is None
  assert "branch" not in blind_pair["left"]
  ```
- [ ] Chạy `uv run --project studio_worker python -m pytest studio_worker/tests/test_evaluation.py -q`. Mở rộng StoryAgent.generate với brief và target_words tùy chọn, giữ hành vi mặc định của caller cũ. Bảo đảm validator và prompt hai nhánh chấp nhận cùng khoảng độ dài. Ghi actual calls cho cả các tool-loop của baseline.
- [ ] Nối màn đánh giá vào Studio. Lưu nhãn relevance trước generation. Đảo trái/phải một lần mỗi case và giữ nguyên khi reload. Thu đánh giá hook → toàn truyện → ý kiến người đọc trước khi mở kết quả QA. Tính hit@3, thắng/hòa/thua, lỗi QA bắt đúng/bỏ sót/sửa oan, lặp họ hook và metric ở mục 6 spec từ audit theo run và attempt.
- [ ] Chạy worker suite, backend suite `uv run pytest -q tests`, E2E Studio và build frontend. Với fake provider, xác minh từ một run_id tìm đủ index → thủ pháp → model calls → QA → review. Canary không xuất hiện ở log/trace của cả hai nhánh.
- [ ] Chạy pilot 10 brief bằng tài khoản đã cấu hình khi người vận hành khởi tạo trên web. Lưu model, cấu hình và index version. So trace bật/tắt riêng trên fixture cố định. Báo độ bao phủ usage và lỗi còn mở, không suy diễn mức tăng readership từ 10 cặp. Commit `feat: evaluate Story Studio quality and cost against baseline`.

## Điều kiện bàn giao

Có thể demo từ trình duyệt với DB tạm: thiết lập → build index → viết → QA sửa → tắt và mở lại worker ở điểm chờ → duyệt → đọc audit và báo cáo. Ghi riêng kết quả CI, smoke local, thử nghiệm model thật và các nền tảng đã kiểm tra. Giữ dữ liệu thử ngoài kho truyện đang dùng.
