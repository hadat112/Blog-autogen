# Story Studio — đặc tả sản phẩm và kiến trúc

**Trạng thái:** thiết kế v1 để triển khai. **Điểm vào:** mục Story Studio trong dashboard, tại `/story-studio`. [Sơ đồ thành phần và tech stack](facebook-story-rag-architecture.html) · [Kế hoạch triển khai](../plans/2026-12-05-facebook-story-rag.md)

## 1. Sản phẩm và phạm vi

Người viết nhập một ý tưởng và nhận một truyện nguyên bản cho độc giả lớn tuổi trên Facebook. Câu mở phải gợi được một câu hỏi cụ thể, cốt truyện dẫn đến lời giải hợp lý. Người viết quyết định duyệt hoặc yêu cầu sửa ngay trên web. Đầu ra v1 là bản nháp được duyệt và audit theo từng lượt viết. Đăng bài, dịch truyện nguồn và đo hành vi người đọc trên Facebook nằm ngoài phạm vi.

Kho đã khảo sát có 132 bài, 131 bài có nội dung, 130 bài có cấu trúc. Mẫu 18 bài gợi ý ba kỹ thuật ban đầu: phá lệ sau thời gian dài, đặt hai sự kiện mâu thuẫn cạnh nhau và dùng chi tiết chỉ người thân mới nhận ra. Đây là giả thuyết để thử trên độc giả mục tiêu. Dữ liệu hiện có chưa chứng minh mức tăng tương tác hoặc cho phép dự đoán quyết định bản quyền của nền tảng.

## 2. Trải nghiệm trên web

| Tình huống | Hành vi cần giao |
|---|---|
| Vào Studio lần đầu | Xem trạng thái chỉ mục và cấu hình AI/embedding. Có thao tác lập chỉ mục, chọn tài khoản và thử lại ngay trên web. |
| Bắt đầu | Nhập ý tưởng, ngôn ngữ và độ dài mục tiêu theo từ. Gửi một lần tạo một run. Khi mất mạng, gửi lại cùng mã yêu cầu sẽ mở run cũ. |
| Đang chạy | Hiển thị bước hiện tại do API trả về và lịch sử gần nhất. Tải lại trang hoặc mở lại run từ lịch sử tiếp tục đúng trạng thái. |
| Chờ duyệt | Desktop đặt bản nháp ở giữa, QA và nguồn tham chiếu bên cạnh. Trên điện thoại đọc truyện trước QA. Xem được đoạn bị đánh dấu, lý do, nguồn đối chiếu và các bản sửa. |
| Quyết định | Duyệt đúng phiên bản đang đọc hoặc yêu cầu sửa với ghi chú. Hai tab duyệt đồng thời chỉ sinh một quyết định hợp lệ. Tab đọc phiên bản cũ được mời tải lại. |
| Điều tra | Mở chi tiết token, model, thời gian và trace theo run. Dữ liệu kỹ thuật thu gọn khi đọc truyện. |

## 3. Thành phần và kho dữ liệu

Dashboard React/TypeScript dùng TanStack Query gọi FastAPI hiện tại. API ghi yêu cầu bền vững vào SQLite và trả run_id. Worker LangGraph Python 3.11 trong cùng repo nhận công việc từ DB. Backend, worker, test và đóng gói dùng chung Python 3.11.x và một lockfile. Worker chạy riêng để công việc dài tiếp tục khi người dùng đóng trang. Bộ khởi chạy phát triển quản lý cả hai tiến trình. Mốc v1 là chạy local trên máy phát triển.

| Thành phần | Trách nhiệm và dữ liệu |
|---|---|
| Pipeline lập chỉ mục | Đọc Articles qua SQLAlchemy. Phân biệt tiêu đề, mở đầu thực, đoạn giữa và lời giải. Gắn bằng chứng hoặc đánh dấu thiếu. Loại bản trùng chính xác theo hash. Khi tổng hợp từng lô, LLM xem các bản dịch cùng cốt truyện như một mẫu. Lưu phương pháp gây tò mò, câu hỏi, dạng lời giải và ID nhóm nguồn. |
| Chỉ mục | SQLite lưu vector float32 chuẩn hóa, model, chiều, ID và phiên bản. Hai tập riêng cho thủ pháp và tóm tắt nguồn. Kiểm tra đủ hai tập rồi chuyển con trỏ active trong một transaction. Run giữ phiên bản tại thời điểm tạo. |
| Retriever | Dùng cùng embedding model đa ngôn ngữ với chỉ mục, tính cosine chính xác bằng NumPy. Trả tối đa 3 thủ pháp khác nhau và ghi ID/điểm để truy vết. Khi index hợp lệ nhưng không có thủ pháp dùng được, chuyển lỗi có thể xử lý về Studio. |
| Writer | Nhận brief và thủ pháp trừu tượng. Tự dựng nhân vật, biến cố, lời giải, viết 3 hook ngắn cho một dàn ý rồi chọn một hook để viết trọn một bản. Writer không nhận nguyên văn các nguồn. |
| Đối chiếu và QA | Tìm nguồn gần bản nháp theo tiêu đề/tóm tắt cấu trúc. QA lượt 1 chỉ đọc phần mở và ghi câu hỏi mà nó gợi ra. Lượt 2 đọc toàn bản, câu hỏi đó và tối đa 2 tóm tắt nguồn. Chỉ mở đoạn bằng chứng khi cần. Kiểm tra quan hệ, thời gian, lời giải và sự trùng lặp ở phần mở, chuỗi biến cố, kết. |
| LangGraph và duyệt | State giữ run_id, phiên bản artifact, bước, số lần sửa và quyết định. QA trả tối đa 3 lỗi có vị trí. Sửa đoạn đối với lỗi cục bộ, dựng lại tiền đề nếu ba phần cùng bám nguồn. Tối đa 1 lượt sửa tự động mỗi run. Sau đó đối chiếu và QA lại, chuyển người duyệt cả khi còn bất đồng. Yêu cầu sửa chủ động của người dùng tạo revision và giữ lịch sử. |

Bước tổng hợp chia tối đa tám nguồn mỗi lô, lưu từng lô thành công để retry. Tận dụng cấu trúc có sẵn trong Pattern Library và loại bản trùng chính xác theo hash trước khi gọi model. Model phân tích chỉ mục có thể chọn qua trường index_model trong cấu hình tài khoản.

Lưu checkpoint LangGraph bằng SQLite saver riêng. Node chờ duyệt dùng interrupt, resume cùng thread_id. SQLite nghiệp vụ là nguồn trạng thái hiển thị, quyết định, phiên bản bản nháp và audit. Phoenix có DB riêng. Cân nhắc PostgreSQL + pgvector khi có worker nhiều máy, tranh chấp ghi hoặc độ trễ quét vector vượt ngân sách đo thực tế.

## 4. Hợp đồng và phục hồi

Prefix API là `/api/story-studio`. Bảng dưới xác định các thao tác bắt buộc. Mọi POST tạo việc hoặc quyết định mang request_id. Cùng ID và payload trả lại kết quả cũ, cùng ID khác payload trả 409.

| Endpoint | Dữ liệu và kết quả |
|---|---|
| GET /status, PUT /settings | Trạng thái worker, index, cấu hình tài khoản/model. Ghi tham chiếu tài khoản AI và model embedding, hỗ trợ kiểm tra provider từ UI. |
| POST /index-builds, GET /index-builds/{id}, POST /index-builds/{id}/retry | Khởi tạo, xem tiến độ và lý do bỏ qua nguồn. Lỗi build giữ nguyên phiên bản đang phục vụ. Retry áp dụng cấu hình đã sửa và dùng lại các lô đã lưu. |
| POST /runs | brief, language, target_words, request_id. Trả 202 với id, status, index_version. Đầu vào trống/độ dài không dương trả 422. Thiếu chỉ mục hoặc worker chưa sẵn sàng trả 409/503 kèm cách khôi phục. |
| GET /runs, GET /runs/{id} | Lịch sử phân trang; chi tiết gồm step, status, draft_version, bản nháp, QA, số liệu và lịch sử revision. |
| POST /runs/{id}/retry | Lên lịch lại bước lỗi có thể phục hồi; bảo toàn các kết quả đã lưu. |
| POST /runs/{id}/reviews | request_id, draft_version, decision (approve hoặc revise), note bắt buộc với revise. Kiểm tra phiên bản và trạng thái trong cùng transaction. |

Run đi qua queued → running → awaiting_review → approved; revise đưa về queued. Lỗi chuyển failed với mã lỗi và khả năng retry. Worker claim có lease hết hạn và khóa cập nhật để hai worker không ghi chồng. Ghi version artifact, chuyển trạng thái và audit nguyên tử. Khi resume, đọc kết quả đã lưu theo khóa logic trước khi gọi lại provider. Nếu mất tiến trình sau khi đã gửi request nhưng trước khi nhận/lưu usage, đánh dấu attempt chưa biết kết quả và yêu cầu retry rõ ràng. Mỗi lần gọi lại có attempt riêng.

## 5. Token, quan sát và audit

Orchestrator truyền ID và chỉ nạp nội dung cần cho từng node. Trần output hiện tại là 2.048 token cho dàn ý, tóm tắt, phân tích nguồn và QA toàn truyện; 1.024 cho QA hook; 8.192 cho tổng hợp chỉ mục. Các trần này bao gồm reasoning do provider báo. Nội dung QA vẫn giới hạn tối đa ba lỗi. Bản thử thật cho thấy trần thấp hơn có thể cắt JSON trước khi model trả nội dung. Với thân truyện, hiệu chỉnh giới hạn theo ngôn ngữ và độ dài người dùng yêu cầu. Nếu output bị cắt hoặc JSON sai, ghi lỗi bước, giữ nguyên bản hợp lệ trước đó.

Tất cả module, từ index, embedding, retrieval, graph, model, QA tới review và bộ chạy thử dùng log JSON qua Python logging. Một trace OpenTelemetry cho mỗi lượt build/generation, một span cho mỗi bước và mỗi lần gọi provider. Xuất OTLP tới Phoenix local. Liên kết review về sau bằng run_id và version. Log theo danh sách trường cho phép gồm timestamp UTC, module, event, level, run_id, trace_id, span_id, attempt và mã lỗi đã lọc. Xoay vòng file log. Timeout của exporter không làm hỏng run.

Audit chỉ ghi thêm, cùng transaction với quyết định nghiệp vụ. Lưu actor, operation_id, event_id, attempt, thời gian, nguyên nhân, phiên bản nguồn/index/model/prompt/rubric, ID thủ pháp và nguồn, phiên bản bản nháp, usage in/out hoặc unknown. Nội dung gốc và bản nháp đọc từ kho có phiên bản. Không xuất secret, prompt hay toàn văn ra log/trace, kể cả stdout/stderr của client và nhánh đối chứng. Audit local dựa vào quyền truy cập file của hệ điều hành.

## 6. Điều kiện nghiệm thu

1. Từ một brief trên web tạo được bản nháp đúng ngôn ngữ, mở lại sau restart, duyệt hoặc sửa đúng version; kiểm tra cả desktop và mobile.
2. Dùng SQLite tạm, provider giả và span exporter trong bộ nhớ kiểm chứng luồng duyệt ngay, QA sửa một lần, thiếu index, index build lỗi, truy xuất rỗng, timeout, submit trùng, hai tab duyệt, audit rollback và Phoenix offline.
3. Đối chiếu số lần gọi provider với audit kể cả retry. Báo median/max latency, lỗi theo module, token vào/ra, coverage usage, tỷ lệ retrieval rỗng, sửa, duyệt ngay và tổng token mọi lượt trên số truyện được duyệt. Mẫu số 0 hiển thị chưa có kết quả. Đo overhead bật/tắt trace trên cùng workload.

## Sau khi bàn giao MVP — backlog Task 7

1. Gắn nhãn 10 brief đa ngôn ngữ trước khi sinh. Giữ các bản dịch cùng nhóm khi chia dữ liệu. Báo hit@3 và xem riêng trường hợp chỉ khớp chủ đề. Theo dõi sự lặp lại họ hook trong các bản được duyệt.
2. Chạy 10 cặp cùng brief, model, ngôn ngữ, độ dài. Đối chứng dùng cách chọn pattern của StoryAgent hiện tại. Đảo thứ tự và ẩn nhánh khi chấm hook, sau đó chấm payoff và độc lập cốt truyện. Cho phép hòa. Ghi lỗi người đọc tự thấy trước khi mở nhận xét QA để xác định lỗi bắt đúng, bỏ sót và sửa oan. Báo thắng/hòa/thua, số bản viết lại và token theo nhánh. Kết quả pilot là căn cứ quyết định thử tiếp trên trang, không đặt ngưỡng tăng tương tác khi chưa có dữ liệu thực.

### Tài liệu kỹ thuật

[LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [OpenTelemetry Python](https://opentelemetry.io/docs/languages/python/instrumentation/) · [Phoenix](https://github.com/Arize-ai/phoenix) · [SQLite](https://www.sqlite.org/whentouse.html) · [pgvector](https://github.com/pgvector/pgvector)


## Tài khoản viết và embedding

Writing/QA dùng account_id đang chọn trong Story Studio, lấy Text Model từ trang Accounts. Embedding dùng embedding_account_id và model gắn với phiên bản chỉ mục. Các chỉ mục cũ dùng account_id đã lưu trong chỉ mục làm tài khoản embedding mặc định. Giao diện cho phép chọn riêng hai tài khoản, ví dụ DeepSeek trực tiếp để viết và Gemini qua router cho embedding. Khi retry lượt viết, worker dùng tài khoản Writing/QA hiện tại và các artifact đã lưu.

Các bước JSON ngắn trên DeepSeek trực tiếp dùng thinking disabled để dành ngân sách cho output có cấu trúc. Trường hợp output trống vẫn giữ usage và finish_reason trong lỗi có kiểu, giúp audit phân biệt cạn output với phản hồi trống. Schema QA cung cấp ví dụ JSON cụ thể.


## Copy và tiêu đề

Màn đọc có ba nút Copy title, Copy content và Copy hook. Hook hiển thị trong khung riêng, lấy caption khớp prefix hoặc đoạn mở đầu cho bản nháp cũ. Copy content lấy nguyên văn story. Prompt title yêu cầu tình huống bất thường cụ thể, quan hệ nhân vật rõ, khoảng trống tò mò và lời hứa được giải đáp trong truyện. Model cân nhắc ba phương án trong cùng lượt viết rồi trả title đã chọn.

## Prompt cache v2

studio_worker/prompts.py dựng một system prompt chung, tiếp theo là REFERENCE_DATA canonical JSON và TASK ở cuối. Draft core dùng cùng thứ tự và cách serialize giữa summarize, QA và repair. Metadata QA/revision được giữ ở phần TASK. Hook QA nhận đúng đoạn mở. Reference và task tạo prompt theo cùng cấu trúc cho lập chỉ mục và sinh truyện.

Mỗi lời gọi giữ usage gốc. API chuẩn hóa prompt_cache_hit_tokens/prompt_cache_miss_tokens của DeepSeek và prompt_tokens_details.cached_tokens của OpenAI-compatible. Usage & audit hiển thị token cache hit/miss và số call có báo cache. Cache thực tế do provider quyết định.

Đo ba request ngắn dùng chung một bản truyện trên DeepSeek cho kết quả hit/miss lần lượt 0/4346, 4096/250, 4096/250. Đây là kết quả cho workload đo, với input ổn định. [DeepSeek Context Caching](https://api-docs.deepseek.com/guides/kv_cache/)
