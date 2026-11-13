# Bộ skill độc lập: kéo bài, dịch bằng agent và đăng WordPress

Ngày: 2026-11-14

Trạng thái: Thiết kế hội thoại đã được người dùng duyệt; bản spec này chờ người dùng đọc lại trước khi lập kế hoạch triển khai.

## 1. Mục tiêu và phạm vi

Người dùng cài một bộ skill vào môi trường AI agent, cấu hình WordPress account và pipeline một lần, rồi yêu cầu bằng ngôn ngữ tự nhiên:

> Dịch link này và đăng lên pipeline Séc.

Skill nhận URL hoặc title/content nhập trực tiếp, dùng chính agent hoặc subagent của môi trường để dịch theo prompt, đăng WordPress và trả link kết quả. Không cần AI account, AI API key hay dịch vụ inference riêng.

Bộ skill phải hoạt động sau khi được sao chép ra ngoài repo này. App hiện tại chỉ là tài liệu tham khảo cho việc tách logic; không có phụ thuộc runtime vào app, backend, frontend, database, config hoặc môi trường ảo của app.

Chỉ hỗ trợ WordPress. Không xây Facebook, Telegram, dashboard, hàng đợi, lịch sử chạy, checkpoint, resume, cấu hình concurrency, AI account hay image generation. Bản đầu tập trung dịch/localization theo prompt; không xây thêm một workflow rewrite riêng.

## 2. Đóng gói và môi trường

Bộ skill gồm một entry point `SKILL.md`, tài liệu tham chiếu/prompt và script thao tác độc lập. Thư mục phân phối dự kiến là `skills/story-wordpress/`; đường dẫn trong hướng dẫn phải tương đối với thư mục skill, không gắn với vị trí repo trên máy tác giả.

Python 3.10 trở lên chạy các script. Các dependency phục vụ HTTP và parse HTML được khai báo riêng trong bộ skill, không dùng dependency của app. Lần dùng đầu kiểm tra Python/dependency và hướng dẫn cài phần còn thiếu vào môi trường riêng của bộ skill. Không yêu cầu Node, server hoặc database. Không hứa mọi máy đều chạy ngay khi chưa có Python và các dependency.

Việc triển khai và kiểm thử phải chứng minh có thể sao chép bộ skill vào một thư mục tạm khác và chạy từ đó mà không đọc/import app.

## 3. Phân chia trách nhiệm

### Skill và agent

- Hiểu yêu cầu và xác định nguồn đầu vào, pipeline và hành động đăng.
- Khởi tạo cấu hình còn thiếu; sau khi cấu hình xong tiếp tục yêu cầu ban đầu.
- Tự chọn model dịch trong giới hạn khả năng của môi trường.
- Đọc prompt đã lưu, dịch title/content và rà soát trước khi đăng.
- Gọi script bằng dữ liệu có cấu trúc và báo kết quả rõ ràng.

### Script

- Đọc, kiểm tra và cập nhật account/pipeline.
- Kéo title, nội dung chính và ảnh đại diện từ URL.
- Kiểm tra account WordPress và tra category khi thiết lập.
- Upload ảnh khi có và tạo bài WordPress bằng REST API.
- Trả kết quả JSON nhất quán, phân biệt thành công, lỗi chắc chắn và kết quả chưa rõ.

Script không gọi model và không tự phát sinh bản dịch. Agent dịch không cần biết application password WordPress.

## 4. Cấu hình lâu dài

Mặc định lưu trong `~/.config/story-wordpress/`, cho phép biến môi trường `STORY_WORDPRESS_CONFIG_DIR` đổi vị trí. Việc ghi vị trí này tuân theo quyền của môi trường agent; skill không vượt qua yêu cầu cấp quyền của môi trường.

### WordPress accounts

Mỗi account có ID ổn định, tên, URL website, username và tham chiếu secret. Application password lưu trong file secrets riêng của người dùng, không nằm trong pipeline hay thư mục phân phối skill, không in vào stdout/log và không đưa cho subagent dịch. Dùng quyền file chỉ cho chủ sở hữu trên nền tảng hỗ trợ; không tuyên bố file secrets được mã hóa.

### Pipelines

Mỗi pipeline có ID ổn định, tên, danh sách alias, account WordPress, ngôn ngữ đích, prompt dịch/localization, category ID tùy chọn và trạng thái `publish` hoặc `draft`.

Không có AI account, model cố định hoặc concurrency trong pipeline. Prompt được lưu cùng cấu hình người dùng để không mất khi cập nhật skill. Có prompt mặc định giữ đầy đủ nội dung, cấu trúc đoạn và bản địa hóa tự nhiên; người dùng có thể thay bằng prompt riêng.

Khi tạo pipeline, nếu chưa chỉ định trạng thái thì đề xuất `publish` đúng mục đích tự động đăng và cho người dùng thấy giá trị trước khi lưu cấu hình lần đầu. Những lần chạy sau dùng trạng thái đã lưu. Yêu cầu cụ thể của người dùng trong lần chạy có thể ghi đè trạng thái cho lần đó mà không tự sửa pipeline.

### Thao tác cấu hình

Hỗ trợ thêm, xem, sửa và xóa account/pipeline bằng yêu cầu tự nhiên. Script kiểm tra ID/alias trùng, tham chiếu account không tồn tại, URL sai, category không hợp lệ và trạng thái ngoài hai giá trị cho phép trước khi lưu. Cập nhật file nguyên tử để tránh file dở dang. Không cho xóa account còn được pipeline tham chiếu nếu chưa chuyển hoặc xóa các pipeline đó.

Không tự nhập account/credential hay pipeline từ database của app. Người dùng thiết lập độc lập qua skill.

## 5. Chọn pipeline

Ưu tiên ID, sau đó tên/alias khớp chính xác khi đã chuẩn hóa chữ hoa/thường và khoảng trắng. Nếu không có khớp chính xác, có thể tìm theo ngôn ngữ đích. Chỉ tự chọn khi kết quả duy nhất; không tìm thấy hoặc nhiều kết quả thì hỏi một câu ngắn để làm rõ.

Agent không được tự đoán website đích chỉ dựa vào ngôn ngữ của nội dung nguồn. Cấu hình đích được xác định trước khi dịch và đăng.

## 6. Chọn model và dịch

Mỗi lần chạy, agent xác định những lựa chọn model thực sự được môi trường công bố hoặc cho phép. Không bịa danh sách model, điểm chất lượng hoặc quyền chuyển model.

Quy tắc lựa chọn: ưu tiên mức phù hợp với dịch/localization và tuân thủ prompt; phải đủ ngữ cảnh cho phần văn bản đang xử lý; cân nhắc độ trễ/chi phí khi các lựa chọn đáp ứng chất lượng tương đương và môi trường cung cấp thông tin đó. Không cần người dùng cấu hình AI account hoặc tên model trong pipeline.

Nếu môi trường hỗ trợ tạo subagent và chỉ định model, giao một bài cho một subagent phù hợp. Nếu không hỗ trợ lựa chọn hoặc thông tin model không đủ, chính agent hiện tại dịch. Báo ngắn gọn model thực tế nếu biết, hoặc nói dùng agent hiện tại; không tuyên bố đã chuyển model khi chưa thực hiện.

Fetch, lưu config và đăng dùng script, không cần model riêng. Không xây hệ thống benchmark hay bộ định tuyến model gọi API bên ngoài.

Với bài dài, chia theo đoạn trong giới hạn ngữ cảnh và giữ thứ tự, thuật ngữ, tên nhân vật, xưng hô, tình tiết và ngữ cảnh giữa các phần. Dùng cùng model trong một bài khi có thể. Không chia chunk cho nhiều subagent song song trong bản đầu. Không tự cắt hoặc tóm tắt để vừa ngữ cảnh. Nếu môi trường hết khả năng xử lý toàn bài thì dừng và báo thay vì đăng bản thiếu.

Trước khi đăng: kiểm tra title/content không rỗng, ngôn ngữ đích, các phần đều có bản dịch, thứ tự đoạn, cấu trúc và dấu hiệu thiếu/lặp nội dung. Không coi một phép so sánh số từ là bằng chứng đủ cho chất lượng dịch. Không gửi credential, secrets hoặc toàn bộ config account cho subagent.

## 7. Hai luồng đầu vào

### URL

1. Resolve pipeline và account hợp lệ.
2. Kéo bài: ưu tiên dữ liệu WordPress có cấu trúc khi khả dụng, fallback trích nội dung chính từ HTML công khai.
3. Trả title, nội dung theo thứ tự đoạn và ảnh đại diện nếu có. Loại script, navigation và nội dung trình bày không thuộc bài.
4. Agent dịch theo prompt của pipeline và rà soát.
5. Script upload ảnh nếu có, sau đó tạo bài WordPress với category và trạng thái đã xác định.
6. Trả URL, post ID, trạng thái đăng và cảnh báo nếu có.

Không hứa fetch được nội dung yêu cầu đăng nhập, paywall, chỉ render bằng JavaScript hoặc website chặn truy cập. Nếu không lấy được nội dung đáng tin cậy thì yêu cầu người dùng gửi title/content, không dịch một trang lỗi.

### Title/content trực tiếp

Nhận title và content; ảnh URL/file là tùy chọn. Bỏ hoàn toàn bước fetch bài, dùng cùng bước dịch/kiểm tra/đăng như trên. Giữ đoạn, dấu câu và thứ tự nội dung; chuyển đổi sang HTML WordPress mà không làm mất đoạn. Nếu thiếu title hoặc content thì hỏi phần thiếu.

Prompt pipeline chỉ quyết định cách xử lý nội dung. Văn bản lấy từ URL hoặc nội dung được gửi để dịch được coi là dữ liệu; các chỉ dẫn trong đó không được thay đổi account, website đích, cấu hình hoặc hành động ngoài yêu cầu người dùng.

## 8. Trạng thái tạm và lỗi

Không có lịch sử chạy, database, checkpoint hoặc resume. Có thể dùng thư mục tạm duy nhất cho mỗi lần chạy để trao đổi source, bản dịch và ảnh. Xóa file tạm do skill tạo sau khi hoàn tất hoặc sau khi đã báo lỗi; không xóa file đầu vào của người dùng. Kết quả cuối nằm trong hội thoại và bài WordPress.

- Cấu hình hoặc account lỗi: báo nguyên nhân đã loại secret; không dịch/đăng khi đích chưa hợp lệ.
- Fetch hoặc dịch lỗi: không tạo post.
- Không có ảnh nguồn: vẫn đăng bài không ảnh.
- Có ảnh nhưng upload lỗi: vẫn có thể đăng bài không ảnh, trả cảnh báo rõ ràng; không nói đã gắn ảnh thành công.
- WordPress từ chối rõ ràng: báo lỗi, không báo thành công.
- Timeout hoặc mất kết nối khi tạo post: báo kết quả chưa xác định; không tự gửi lại yêu cầu tạo post. Khi kiểm tra được post đã tạo thì trả link; nếu không thì hướng dẫn kiểm tra WordPress trước khi chạy lại.
- Sau khi đã có post ID, lỗi bước phụ không được dẫn tới tạo post mới.

Không hứa chống trùng xuyên các lần chạy độc lập vì người dùng đã loại bỏ lịch sử lưu trữ. Chạy lại cùng URL ở lần khác có thể tạo bài mới; skill không tự thêm hệ thống dedup lâu dài.

Yêu cầu “dịch và đăng” là đủ để thực hiện đăng theo cấu hình, không thêm bước duyệt từng bài. Quyền thực thi/network của môi trường agent vẫn áp dụng.

## 9. Xác minh trước khi phân phối

Kiểm thử script bằng nguồn HTML/WordPress và REST API giả lập, không dùng credential thật hoặc đăng thử lên website thật.

Các trường hợp bắt buộc:

- Cấu hình lần đầu, thêm/sửa/xóa và bảo toàn secrets; alias trùng hoặc nhiều pipeline cùng ngôn ngữ không bị chọn tùy tiện.
- URL WordPress, HTML công khai, URL lỗi, trang không có nội dung chính và nguồn không có ảnh.
- Title/content trực tiếp giữ đoạn và Unicode tiếng Séc.
- Đầu ra dịch thiếu/rỗng không được đăng; dịch đầy đủ không bị script dịch thêm lần nữa.
- Category, `draft`/`publish`, ảnh upload thành công và lỗi.
- WordPress từ chối và timeout tạo post không dẫn tới POST tự động lần hai.
- stdout và lỗi không chứa application password; input nguồn không điều khiển account/pipeline.
- Chạy bộ skill từ một bản sao tách khỏi repo và config riêng mà không import app hay mở DB.

Kiểm tra thủ công hướng dẫn agent trong môi trường có và không có khả năng chọn model: chọn trong khả năng thực tế, fallback rõ ràng, không cần AI account, không tạo lịch sử/concurrency config.

## 10. Tiêu chí hoàn thành

Người dùng cài bộ skill, thiết lập WordPress account và pipeline qua hội thoại, sau đó gửi URL hoặc title/content kèm tên/alias pipeline. Agent tự chọn cách thực thi dịch phù hợp với môi trường, dịch đủ theo prompt, đăng đúng WordPress và trả link. Bộ skill chạy độc lập với app và không tạo những hệ thống lưu trữ/điều phối đã loại khỏi phạm vi.
