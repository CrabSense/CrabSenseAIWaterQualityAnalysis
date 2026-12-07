# WF04 — đối chiếu ảnh bộ test ngày 07/12/2026

Các ảnh do chủ dự án cung cấp được dùng để phiên âm nhãn, mức màu và hướng dẫn. Chúng không phải ảnh dung dịch chuẩn để fit hoặc kiểm chứng đường hiệu chuẩn RGB. Không gán danh tính hãng cho thẻ không có tên hãng, không thay chữ số in bằng phép tính suy đoán.

## Dữ liệu đọc được

| Nguồn | Dữ liệu nhìn thấy | Cách lưu trong API |
| --- | --- | --- |
| Ảnh sản phẩm VASTOCEAN NO3 | Nước biển: 0; 6; 12,5; 25; 50. Nước ngọt: 0; 12,5; 25; 50; 100. Đơn vị in mg NO3-/L. | Hai `chart_scales` riêng; không chọn loại nước mặc định hoặc nhân đôi toàn bộ giá trị. |
| Thẻ NO2 | 0; 0,25; 0,5; 1; 2; 5 mg/L, nhãn freshwater/saltwater; không thấy hãng. | Reference ảnh riêng, `kit=null`. Bộ Sera cũ vẫn là một recipe được hỗ trợ, không được xem là danh tính của thẻ mới. |
| Thẻ NH4/pH | Mức màu 0; 0,5; 1; 3; 5 mg/L; hàng bảng 0,5; 1; 3; 5; cột pH 7; 7,5; 8; 8,5; 9. | Revision `owner-nh4-photo-20261207-v2`; đầu vào theo nhãn NH4+, đầu ra in NH3; chưa xác thực đại lượng hóa học của kit. |
| Ảnh hướng dẫn trên hộp NH3/NH4 | 5 mL; 5 giọt I rồi lắc; 5 giọt II rồi lắc; sau khoảng 10 phút so màu, nhìn ngang. | Reference hướng dẫn riêng, khớp timer 600 giây và side view hiện có. Mặt ảnh này không xác minh hãng/lô. |
| Ảnh hướng dẫn INDOBIO, ghi Sera NO2 04410 | 5 mL; 5 giọt thuốc 1 rồi lắc; 5 giọt thuốc 2 rồi lắc; chờ 5 phút. | Khớp recipe Sera NO2 và timer 300 giây. Không tự xác định thẻ NO2 rời ở ảnh trước là cùng revision. |

Ô NH4=3,0, pH=8,5 nhìn thấy in **0,03**, khác bản chép cũ 0,30 và không nhất quán với các ô lân cận. Giữ chữ in làm bằng chứng; lookup ô này trả `unavailable / ambiguous_printed_cell` với giá trị null. Không sửa thành 0,30 và không trả 0,03 như một kết quả đã xác nhận. Các ô còn lại chỉ trả `reference_only` khi giá trị và pH khớp chính xác; không làm tròn hoặc nội suy.

## Hướng dẫn NO3 và NH3 đã đối chiếu

[Ảnh hướng dẫn NO3 trên trang SeaSun do chủ dự án dẫn](https://seasunaquarium.com/shop/images/stories/product_link/vastocean%20no3%20test%2001.jpg) thể hiện: tráng hai lần, 5 mL, 7 giọt thuốc 1 và trộn, 7 giọt thuốc 2 và trộn, 1/3 muỗng bột và lắc 10 giây, 7 giọt thuốc 3 và trộn, chờ 2 phút, so màu nhìn ngang với nền trắng. Đây là ảnh hướng dẫn do nhà bán hàng đăng, có watermark HuaLin Pets; chưa xác minh nhà sản xuất phát hành hoặc revision/lô thực tế. Nội dung ảnh khớp recipe firmware hiện có. Bản mô tả ban đầu bỏ bước bột, ghi 3–5 phút và nhìn từ trên không khớp ảnh hướng dẫn trong chính nguồn đã dẫn.

Chủ dự án xác nhận đoạn hai thuốc thử 5+5 giọt là NH3/NH4. Ảnh mặt hộp bổ sung sau đó ghi khoảng **10 phút**, giải quyết khác biệt với đoạn văn 3–5 phút. Sau đó chủ dự án gửi lại ảnh hướng dẫn NO3 cùng nội dung với SeaSun và ảnh hướng dẫn Sera NO2 04410 ghi **5 phút**. Firmware, catalog BE và AI tiếp tục giữ NO2=300, NO3=120, NH3=600 giây. Thẻ NO2 rời có mức 0,25 vẫn là reference riêng; ảnh hướng dẫn Sera không tự chứng minh thẻ đó thuộc cùng revision.

## Bằng chứng phiên âm

Các ảnh gốc thuộc nội dung chủ dự án cung cấp, không được chép vào repo. Dùng SHA-256 để đối chiếu đúng ảnh:

| Ảnh | SHA-256 |
| --- | --- |
| NO3 sản phẩm/thẻ | `12bc22adba96282c690c8204ee1ed92d878cee82297019fbd2f48f4dce1eeb90` |
| NO2 thẻ | `6a7c777c8f0ee9f0167f0952d36737a31c5a1e82a7188d5898bc3cc09f3708bc` |
| NH4/pH thẻ | `f3a2a77371f6b98fcc100b2074ae36e86d78e2d1b3821770c107cd1b1339a36f` |
| NH3/NH4 hướng dẫn trên hộp | `1a8dafd7ee7db9b3de376f433c00c86718b323ecad708fe42bb0c3619f7d947e` |
| NO3 hướng dẫn bổ sung | `0fc0ca5b54f75aa423708f1103e9f8787b4652844729d3fb67a1cc854913453a` |
| NO2 Sera hướng dẫn bổ sung | `7604f1a4547ed6ca94040d9164bbc145fcf3afe2de0495ab16e90ab4676e17ed` |

## Phối hợp triển khai

Triển khai AI hỗ trợ v2 trước, rồi BE gửi `reference_revision=owner-nh4-photo-20261207-v2`. AI trả unavailable với revision v1 cho caller cũ không chọn revision; BE cũ hiểu được phản hồi này. BE mới kiểm revision trả về đúng v2. Dữ liệu kết quả v1 đã lưu được đọc và retry từ snapshot cũ, không tính lại hoặc sửa lịch sử. FE gọi lựa chọn này là “Thẻ NH4 từ ảnh đã cung cấp”.
