# Story Studio Implementation Plan

> **For agentic workers:** Use executing-plans for inline execution or subagent-driven-development for delegated execution. Track each step with the checkboxes below.

**Goal:** Người viết có thể tạo, kiểm tra và duyệt một truyện nguyên bản từ brief trên dashboard.

**Architecture:** API và UI hiện tại giao tiếp với worker qua hàng đợi SQLite bền vững. LangGraph điều phối workflow và tạm dừng khi chờ người duyệt. Audit nghiệp vụ, checkpoint và trace phục vụ ba nhu cầu riêng.

**Tech Stack:** FastAPI, SQLAlchemy, SQLite, Python 3.11.x cho toàn dự án, LangGraph, NumPy, OpenTelemetry, Phoenix, React/TypeScript, TanStack Query, pytest và Playwright.

**Spec:** [Đặc tả Story Studio](../specs/2026-12-05-facebook-story-rag-design.md) · [Sơ đồ](../specs/facebook-story-rag-architecture.html)

## Global Constraints

- API, worker, test và bản cài dùng Python 3.11.x, chung pyproject.toml và uv.lock tại root.
- Giao diện người dùng là /story-studio. Mọi thao tác tạo index, viết, sửa và duyệt đều thực hiện được trên web.
- Tối đa 3 thủ pháp, 3 hook cho một dàn ý, 2 tóm tắt nguồn cho QA, 3 lỗi QA và 1 lượt sửa tự động mỗi run.
- SQLite ứng dụng giữ audit cùng trạng thái. Checkpointer và Phoenix dùng DB riêng. Token thiếu là unknown.
- V1 kết thúc ở bản nháp được duyệt và audit tra được từ web.

## Review Focus

| Điều kiện | Hành vi mong đợi | Task |
|---|---|---|
| Crash giữa lúc provider nhận request và lúc lưu kết quả | Attempt unknown, retry rõ ràng, không tự tính lại usage | 2, 4 |
| Một truyện xuất hiện ở hai ngôn ngữ hoặc chỉ có phần 2 | Giữ nhóm nguồn, phân biệt dữ liệu mở bài với đoạn giữa | 3 |
| Đổi embedding model khi còn run đang dở | Run dùng index_version đã ghim | 3, 4 |
| Hai tab duyệt hai revision hoặc gửi lại sau timeout | Chỉ ghi một quyết định hợp lệ | 1, 5, 6 |
| Client in trực tiếp prompt tới stderr khi viết truyện | Dữ liệu đánh dấu bí mật không xuất hiện ở bất cứ sink nào | 2 |

## Thứ tự giao hàng và cách chạy

1 → 2 → 3 → 4 → 5 → 6 cho đường chạy sản phẩm.  Mỗi task chốt bằng một commit riêng chỉ chứa các file trong phạm vi task. Các lệnh chạy từ root, trừ khi có chỉ dẫn khác. Mọi DB của test nằm trong thư mục tạm. Khai báo helper/fixture được dùng trong ví dụ ngay trong file test tương ứng.

### Task 1 — Hợp đồng dữ liệu và audit nguyên tử

**Files:** sửa `app/db/models.py`, `app/db/migrations.py`; tạo `app/services/story_studio_store.py`, `tests/studio/test_store.py`. Dùng quy trình backup/migration hiện có, kế tiếp revision 12 tại thời điểm viết plan.

**Interface:** Store nhận SQLAlchemy session. `create_run(request_id, payload, index_version)` trả run. `review(run_id, draft_version, decision, note, request_id)` trả kết quả đã lưu hoặc báo xung đột.

- [ ] Viết test trên DB cũ và DB mới. Test lại cùng request_id, payload khác, revision cũ, audit insert bị lỗi và hai session cùng duyệt. Ví dụ
  ```python
  first = store.create_run("r1", brief, "idx1")
  assert store.create_run("r1", brief, "idx1").id == first.id
  with pytest.raises(Conflict):
      store.create_run("r1", dict(brief, target_words=900), "idx1")
  ```
- [ ] Chạy `uv run --extra dev pytest tests/studio/test_store.py -q` và xác nhận thiếu model/store.
- [ ] Tạo bảng run, draft_revision, operation, provider_attempt, audit_event, work_item, index_build, index_entry và cấu hình Studio. Dùng unique (run_id, version), unique request_id theo loại thao tác, dấu vân tay payload, trạng thái lease và khóa duy nhất cho một kết quả logic. Dùng UPDATE có điều kiện `WHERE id=:id AND draft_version=:version AND status='awaiting_review'`, kiểm tra rowcount rồi ghi audit trong cùng transaction.
- [ ] Chạy lại test cùng `uv run --extra dev pytest tests/db/test_migrations.py -q`. Kiểm tra rollback giữ nguyên version và audit. Commit `feat: persist Story Studio runs and decisions`.

### Task 2 — Runtime worker, provider và telemetry

**Files:** sửa `pyproject.toml`, `uv.lock`; tạo `studio_worker/__init__.py`, `studio_worker/providers.py`, `studio_worker/telemetry.py`, `tests/studio/test_provider.py`; kiểm tra `app/services/ai_client_factory.py`, `app/integrations/ai/openai_compatible.py` và `app/domain/story_agent.py`.

**Interface:** `StudioProvider(db, account_id, run_id, client=None).generate(step, messages)` trả JSON đã parse và ghi usage/attempt vào DB. `StudioProvider.embed(texts, model)` trả vector chuẩn hóa theo thứ tự input. Dùng fake cho cả hai trong CI.

- [ ] Viết test cho missing usage, provider từ chối embedding, timeout, cắt output và exporter hỏng. Đưa chuỗi canary vào prompt/header và kiểm tra cả log, console và span.
  ```python
  assert db.scalar(select(StudioAttempt)).usage is None
  assert "secret-canary" not in caplog.text + capsys.readouterr().err
  assert [s.name for s in exporter.get_finished_spans()].count("model.call") == 1
  ```
- [ ] Khai báo LangGraph trong project gốc cùng SQLite saver, NumPy, OTLP exporter và pytest dev. Phoenix server chạy riêng. Chạy `uv run --extra dev python -m pytest tests/studio/test_provider.py -q` trước khi thêm adapter.
- [ ] Tái sử dụng account factory và đường `chat_with_meta` nơi tương thích, giữ nguyên hợp đồng caller cũ. Cài adapter embedding theo cấu hình provider và kiểm tra số lượng, chiều, giá trị hữu hạn. Chỉ một tầng sở hữu accounting cho từng outbound call thực tế. Lưu attempt trước khi gửi và kết quả sau khi nhận. Dùng log JSON xoay vòng, batch OTLP có timeout, metadata allowlist. Thay đường print/log payload thô được sử dụng bởi Studio bằng metadata an toàn.
- [ ] Chạy lại test, kiểm tra capsys cả out/err và serialize toàn bộ span attributes. Chạy regression test client hiện có. Commit `feat: instrument Studio model and embedding calls`.

### Task 3 — Xây và tìm kiếm chỉ mục có phiên bản

**Files:** tạo `studio_worker/indexing.py`, `studio_worker/retrieval.py`, `tests/studio/test_retrieval.py`. Đọc cấu trúc nguồn ở `app/services/pattern_collection_service.py` và `app/domain/pattern_analyzer.py`.

**Interface:** `build_index(db, index_id)` lưu version rồi activate. `rank_entries(query, entries, limit=3)` tìm cosine và trả ID, score cùng metadata. Node retrieve/compare trong runner dùng embedding model của index_version đã ghim để gọi hàm này trên hai tập riêng.

- [ ] Dựng fixture có bài đủ, bài chỉ có tiêu đề, “Part 2”, bản dịch và bài trùng. Cho fake embedding vector nhỏ có thứ tự cosine biết trước. Kiểm tra
  ```python
  assert [hit["id"] for hit in rank_entries(query, entries, 3)] == ["habit", "clue"]
  assert active_version() == "v1"  # sau khi fake provider làm build v2 lỗi
  ```
- [ ] Chạy `uv run --extra dev python -m pytest tests/studio/test_retrieval.py -q` để xác nhận thất bại.
- [ ] Chụp hash/version nguồn. Gom trùng chính xác bằng hash, dùng tóm tắt đa ngôn ngữ để đề xuất cặp dịch, so chuỗi biến cố trước khi gộp. Lưu group ID và evidence. Tổng hợp thẻ từ nhiều nhóm độc lập, loại tên riêng và tình tiết đặc trưng trước khi cấp cho Writer. Tách tập thẻ khỏi tập tóm tắt nguồn. Lưu BLOB float32 chuẩn hóa, loại vector zero/NaN, giữ version cũ cho run đang dở.
- [ ] Kiểm tra thứ tự top-k trên fixture bằng `scores = matrix @ normalized_query`, giới hạn theo số mục có sẵn và khử trùng thẻ. Test rollback activation khi chỉ một tập build thành công, embedding sai chiều và không có kết quả. Chạy lại suite rồi commit `feat: index narrative techniques and retrieve source evidence`.

### Task 4 — Graph sinh, kiểm và sửa truyện

**Files:** tạo `studio_worker/graph.py`, `studio_worker/runner.py`, `studio_worker/worker.py`, `tests/studio/test_graph.py`. Dùng store, adapter và retriever ở task 1–3.

**Interface:** `worker.tick()` claim một StudioRun đang queued và gọi `run_story(db, run_id)`. Thread_id gồm run_id và revision gốc. `resume_saved_review(run_id, draft_version, decision)` hoàn tất node duyệt; `sync_review_decisions(db)` phục hồi đồng bộ checkpoint từ audit. Node cache artifact theo run, revision, step và iteration.

- [ ] Fake QA trả lỗi hai lần. Test hook QA chỉ được nhận hook, kiểm nguồn chỉ nhận tối đa hai tóm tắt, sửa đúng đoạn, hết ngân sách sửa thì tới awaiting_review. Test restart tại interrupt, resume approve và human revise.
  ```python
  assert run.status == "awaiting_review"
  assert calls.count("repair") == 1
  assert len(saved_outline["hooks"]) == 3
  ```
- [ ] Chạy `uv run --extra dev python -m pytest tests/studio/test_graph.py -q` trước khi tạo graph.
- [ ] Nối retrieve → outline/hooks → draft → nearest_sources → hook_qa → story_qa → repair hoặc interrupt. Điều kiện sửa là lỗi cụ thể và auto_revisions < 1. Sau repair quay lại nearest_sources. Node duyệt xử lý kết quả resume ở bước riêng, giữ interrupt thuần để khi node chạy lại không ghi thêm bản nháp. Lưu hook chọn và lý do; tách phần gốc khỏi prompt Writer. Truncate/invalid JSON chuyển lỗi rõ ràng tới run.
- [ ] Dùng lease heartbeat, kiểm tra quyền sở hữu trước khi finalize. Test crash sau artifact commit nhưng trước checkpoint (tái sử dụng artifact), crash sau outbound chưa có kết quả (unknown, chờ retry), index mới được kích hoạt giữa chừng (dùng bản ghim). Kiểm tra lỗi audit rollback và restart không tính lại token.
- [ ] Chạy lại suite. Commit `feat: orchestrate durable drafting and QA with LangGraph`.

### Task 5 — API, cấu hình và khởi động local

**Files:** tạo `app/api/routes/story_studio.py`, `tests/studio/test_api.py`; sửa `app/api/main.py`, `dev.sh`, `dev.bat`. Đọc error envelope của main và các route jobs hiện có trước khi nối.

**Interface:** triển khai bảng endpoint tại mục 4 của spec. Run detail gồm id, status, step, draft_version, revisions, qa, source_matches, usage, trace_id, retryable và error_code. Status trả worker_ready, active_index_version, build_id, settings và khả năng embedding.

- [ ] Viết API test qua TestClient, dùng worker heartbeat giả, store SQLite tạm. Kiểm tra cuộc gọi lặp khi mất response và hai quyết định đồng thời.
  ```python
  created = client.post("/api/story-studio/runs", json=payload)
  assert created.status_code == 202
  assert client.post("/api/story-studio/runs", json=payload).json()["id"] == created.json()["id"]
  ```
- [ ] Chạy `uv run --extra dev pytest tests/studio/test_api.py -q`. Thêm schemas/route, đăng ký trước catch-all của SPA. Khi retry hoặc revise, enqueue cùng transaction với cập nhật trạng thái. Phân biệt 422 brief sai, 409 stale/missing index, 503 worker offline. Trả metadata cấu hình đã lọc, chỉ tham chiếu account ID.
- [ ] Bổ sung khởi chạy và cleanup worker với `uv run python -m studio_worker.worker` từ root trong hai script dev. Chạy migration hoàn tất trước khi worker claim việc. Khi worker lỗi, app thông thường vẫn khởi động được và Studio giải thích tình trạng. Kiểm tra môi trường backend không import LangGraph.
- [ ] Chạy lại test, kiểm tra một lượt index giả qua HTTP tới worker thật với fake provider. Commit `feat: expose Studio workflow and readiness APIs`.

### Task 6 — Màn Story Studio

**Files:** tạo `frontend/src/pages/StoryStudio/index.tsx`, `frontend/src/api/storyStudio.ts`, `frontend/e2e/story-studio.spec.ts`; sửa `frontend/src/App.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/components/Layout.tsx`. Dùng lại client, form controls và timeline hiện có.

**Interface:** TanStack Query dùng contract task 5. URL `/story-studio?run=<id>` mở lại một run. Chỉ polling run/build đang chạy. Nút submit giữ request_id qua lần gửi lại; review mang draft_version đã hiển thị.

- [ ] Viết Playwright fixture mock HTTP cho trạng thái fresh → build → ready → running → awaiting_review. Bao phủ save settings, chọn account/model, nhập ý tưởng/ngôn ngữ/độ dài, reload từ URL, sửa có ghi chú, stale version và duyệt.
  ```typescript
  await page.getByRole('button', { name: 'Approve draft' }).click()
  await expect(page.getByRole('status')).toContainText('Approved')
  ```
- [ ] Chạy từ frontend: `pnpm exec playwright test story-studio.spec.ts`; xác nhận thiếu route. Thêm route/sidebar và form theo ngôn ngữ giao diện hiện có. Nối nút lập index, lỗi có thể retry, lịch sử phân trang và timeline vào dữ liệu API thật.
- [ ] Dựng reader/QA panel cho desktop, thứ tự reader → QA trên mobile; hiển thị bằng chứng vị trí, lịch sử revision, nguồn và chi tiết token/trace. Khi API trả 409, tải version mới và yêu cầu người dùng đọc trước khi duyệt. Với approve giữ nguyên bản đã đọc cho đến khi server xác nhận.
- [ ] Chạy E2E ở 1440px và 390px, `pnpm build` và smoke với worker fake provider thật qua HTTP. Commit `feat: add web-based Story Studio review workflow`.

## Điều kiện bàn giao

Có thể demo từ trình duyệt với DB tạm: thiết lập → build index → viết → QA sửa → tắt và mở lại worker ở điểm chờ → duyệt → đọc audit theo run_id. Ghi riêng kết quả CI, smoke local, thử nghiệm model thật và các nền tảng đã kiểm tra. Giữ dữ liệu thử ngoài kho truyện đang dùng.

## Backlog sau MVP

Task 7 (benchmark 10 cặp, màn chấm ẩn danh và báo cáo so hai nhánh) chỉ bắt đầu theo yêu cầu sau khi đã dùng được luồng chính.


## Ghi nhận triển khai

Task 1–6 đã có code và ca kiểm tra tương ứng. Các checkbox phía trên giữ lịch sử kế hoạch TDD ban đầu. Commit cho phần còn lại được gom một lần theo yêu cầu của người dùng.

| Phần | Vị trí thực tế và kiểm tra |
|---|---|
| Lưu run/audit | app/services/story_studio_store.py; tests/studio/test_store.py |
| Provider và trace | studio_worker/providers.py, telemetry.py; test_provider.py và test_telemetry.py |
| Chỉ mục | studio_worker/indexing.py, retrieval.py; test_indexing.py và test_retrieval.py |
| Graph và phục hồi | studio_worker/graph.py, runner.py, worker.py, outputs.py; test_graph.py, test_runner.py, test_worker.py, test_outputs.py |
| API | app/api/routes/story_studio.py chứa schemas và routes; tests/studio/test_api.py |
| Web | frontend/src/pages/StoryStudio/index.tsx; frontend/e2e/story-studio.spec.ts |

Bài thử thật đã tạo và duyệt được truyện qua trình duyệt, giữ bản đã duyệt sau reload, và xác nhận hook được chọn ở đầu bài. Kho local đã có 60 thủ pháp và 131 vector nguồn sau loại trùng chính xác. Phoenix đã nhận trace theo run_id. Review độc lập dừng giữa chừng do giới hạn credit của workspace; các phát hiện đã được sửa, sau đó thực hiện thêm lượt tự rà và kiểm thử hồi quy.
