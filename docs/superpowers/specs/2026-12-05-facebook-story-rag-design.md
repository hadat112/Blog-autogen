# RAG cho sáng tác truyện Facebook

## Mục tiêu

Xây module thử nghiệm chạy độc lập trong repo story-autogen. Độc giả mục tiêu là người lớn tuổi đọc truyện trên Facebook. Bản thử nghiệm đánh giá khả năng viết câu đầu khiến người đọc muốn đọc tiếp, giải đáp thỏa đáng điều câu đầu gợi ra và xây dựng cốt truyện độc lập với các bài nguồn.

## Dữ liệu nghiên cứu

Tại thời điểm khảo sát, SQLite chứa 132 bài, trong đó 131 bài có nội dung và 130 bài có dữ liệu cấu trúc. Mẫu đọc gồm tiêu đề, đoạn đầu và trường hook của 18 bài. Ba thủ pháp ban đầu là phá vỡ một thói quen lâu năm, đặt cạnh nhau hai sự kiện có vẻ mâu thuẫn và để người thân nhận ra một chi tiết khác thường. Đây là giả thuyết biên tập. Mẫu chưa cung cấp bằng chứng về tỷ lệ giữ chân độc giả.

## Luồng dữ liệu và ranh giới

1. Bộ phân tích đọc tiêu đề, đoạn mở, cấu trúc và lời giải từ kho SQLite. Nó ghi rõ phần quan sát đến từ tiêu đề hay thân bài. Khi nội dung bắt đầu ở phần sau hoặc thiếu lời giải, nó chỉ sử dụng phần có căn cứ.
2. Bộ tổng hợp rút thủ pháp chung từ nhiều bài. Mỗi mục mô tả cách gây tò mò, câu hỏi mà người đọc hình thành và cách tác giả có thể giải đáp. Mục lưu ID nguồn để kiểm tra. Câu thoại, tên nhân vật và chuỗi biến cố đặc trưng của từng nguồn được loại khỏi nội dung cấp cho agent viết.
3. Chỉ mục vector chứa embedding của mô tả thủ pháp. SQLite giữ dữ liệu gốc để có thể tạo lại chỉ mục. Mỗi lần dựng chỉ mục tạo một phiên bản riêng và chỉ chuyển sang dùng sau khi dựng thành công.
4. Agent nhận ý tưởng, truy xuất thủ pháp phù hợp, tự xây nhân vật, tình huống và lời giải. Agent viết ba câu mở cho cùng dàn ý, chọn câu gợi được câu hỏi cụ thể nhất rồi hoàn thiện bản nháp. Khi thiếu kết quả truy xuất, lượt thử ghi nhận tình trạng đó để phân biệt lỗi tìm kiếm với lỗi sáng tác.
5. Sau khi viết, bộ đối chiếu tìm bài nguồn gần nhất bằng tiêu đề và tóm tắt cấu trúc trong kho. Với quy mô thử nghiệm, có thể so trực tiếp với toàn bộ tập tóm tắt. Người duyệt xem tình huống mở, chuỗi biến cố và cú kết của các bài gần nhất. Nếu cả ba cùng bám theo một nguồn, bản nháp quay lại bước dựng cốt truyện. Điểm gần nhau dùng để chọn bài cần đọc đối chiếu.

## Thử nghiệm và quyết định tích hợp

Dùng cùng 10 ý tưởng, ngôn ngữ, model và yêu cầu độ dài cho hai nhánh. Nhánh đối chứng dùng cách chọn pattern hiện tại, nhánh thử nghiệm dùng truy xuất thủ pháp. Lớp chạy thử truyền cùng ý tưởng vào cả hai nhánh. Ghi lại ý tưởng, thủ pháp được chọn, ba phương án hook của nhánh RAG và bản nháp cuối để truy nguyên kết quả.

Ẩn tên nhánh và đảo thứ tự hai bản trong từng cặp. Người duyệt đọc riêng câu đầu để chọn bản muốn đọc tiếp, sau đó đọc toàn truyện để chọn bản giải đáp tốt hơn. Cho phép chấm hòa. Cuối cùng đối chiếu từng bản với kho nguồn và ghi nhận các trường hợp phải dựng lại cốt truyện. Báo cáo số thắng, hòa, thua cho từng tiêu chí và số bản phải viết lại của mỗi nhánh.

Kết quả dùng để quyết định có thử nghiệm tiếp trên trang hay chỉnh lại bước phân tích, truy xuất hoặc sáng tác. Phạm vi lần này kết thúc ở bản nháp được duyệt và báo cáo so sánh. Việc xuất bản và đo hành vi thực tế trên Facebook thuộc giai đoạn sau.
