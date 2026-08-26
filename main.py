from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient
from pydantic import BaseModel
from typing import Optional
import re

# 1. Khởi tạo ứng dụng FastAPI
app = FastAPI(
    title="API Bất Động Sản & Định Giá",
    description="Hệ thống Backend kết nối MongoDB Atlas và hỗ trợ định giá BDS",
    version="1.0.0"
)

# 2. Cấu hình CORS để giao diện trên Vercel kết nối vào không bị lỗi bảo mật
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Cho phép mọi nguồn (Vercel, Localhost,...) kết nối
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 3. Kết nối MongoDB Atlas (Đã gắn link của bạn)
MONGO_URI = "mongodb+srv://BDS:chamdeptrai@cluster0.wacsg60.mongodb.net/?appName=Cluster0"

try:
    client = MongoClient(MONGO_URI)
    db = client['du_an_bds']
    collection = db['tat_ca_tin_rao']
    print("✅ Kết nối MongoDB Atlas thành công!")
except Exception as e:
    print(f"❌ Lỗi kết nối MongoDB: {e}")


# Model cấu trúc dữ liệu gửi lên khi muốn Định Giá
class DinhGiaRequest(BaseModel):
    province: str
    area: float  # Diện tích (m2)


# ========================================================
# CÁC CỬA SỔ API (ENDPOINTS) CUNG CẤP CHO FRONTEND VERCEL
# ========================================================

# 1. Trang chủ kiểm tra hệ thống
@app.get("/")
def home():
    return {
        "status": "success",
        "message": "🚀 Backend Bất Động Sản đang hoạt động cực mượt!"
    }


# 2. Lấy danh sách bất động sản (Hỗ trợ phân trang/giới hạn số lượng)
@app.get("/api/danh-sach")
def lay_danh_sach(limit: int = 20, page: int = 1):
    try:
        skip = (page - 1) * limit
        data = list(collection.find({}, {"_id": 0}).skip(skip).limit(limit))
        total_records = collection.count_documents({})
        
        return {
            "status": "success",
            "page": page,
            "limit": limit,
            "total_records": total_records,
            "data": data
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# 3. Tìm kiếm / Lọc nhà đất theo tỉnh thành
@app.get("/api/tim-kiem/{province}")
def tim_kiem_theo_tinh(province: str, limit: int = 20):
    try:
        query = {"province": {"$regex": province, "$options": "i"}}
        data = list(collection.find(query, {"_id": 0}).limit(limit))
        return {
            "status": "success",
            "province": province,
            "count": len(data),
            "data": data
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# 4. TÍNH NĂNG ĐỊNH GIÁ BẤT ĐỘNG SẢN TỰ ĐỘNG
@app.post("/api/dinh-gia")
def dinh_gia_bat_dong_san(request: DinhGiaRequest):
    """
    API nhận vào: tỉnh thành và diện tích (m2)
    Tự động quét database MongoDB để tính đơn giá trung bình m2 tại tỉnh đó
    và đưa ra mức giá dự đoán hợp lý nhất!
    """
    try:
        # Tìm tất cả bài đăng của tỉnh thành đó
        query = {"province": {"$regex": request.province, "$options": "i"}}
        items = list(collection.find(query, {"_id": 0, "price": 1, "area": 1}))

        if not items:
            return {
                "status": "warning",
                "message": f"Chưa đủ dữ liệu thị trường cho khu vực '{request.province}' để định giá chính xác."
            }

        don_gia_list = []

        # Xử lý trích xuất số từ chuỗi 'price' và 'area'
        for item in items:
            price_str = str(item.get('price', ''))
            area_str = str(item.get('area', ''))

            # Lấy số diện tích
            area_match = re.search(r'(\d+[\.,]?\d*)', area_str)
            
            # Tính toán đơn giá sơ bộ từ dữ liệu thô
            if area_match:
                area_val = float(area_match.group(1).replace(',', '.'))
                
                # Trích xuất giá (Triệu hoặc Tỷ)
                if 'tỷ' in price_str.lower() or 'ty' in price_str.lower():
                    price_match = re.search(r'(\d+[\.,]?\d*)', price_str)
                    if price_match and area_val > 0:
                        price_ty = float(price_match.group(1).replace(',', '.'))
                        price_trieu = price_ty * 1000
                        don_gia_m2 = price_trieu / area_val
                        don_gia_list.append(don_gia_m2)

                elif 'triệu' in price_str.lower() or 'trieu' in price_str.lower():
                    price_match = re.search(r'(\d+[\.,]?\d*)', price_str)
                    if price_match and area_val > 0:
                        price_trieu = float(price_match.group(1).replace(',', '.'))
                        don_gia_m2 = price_trieu / area_val
                        don_gia_list.append(don_gia_m2)

        if not don_gia_list:
            # Đơn giá mặc định thị trường chung nếu dữ liệu tỉnh quá thô
            avg_price_per_m2 = 45.0  # ~45 triệu/m2
        else:
            # Loại bỏ các giá trị dị biệt quá cao/thấp để tính trung bình chuẩn
            don_gia_list.sort()
            clean_list = don_gia_list[int(len(don_gia_list)*0.1) : int(len(don_gia_list)*0.9)] or don_gia_list
            avg_price_per_m2 = sum(clean_list) / len(clean_list)

        # Tính tổng giá ước tính cho căn nhà
        tong_gia_du_doan_trieu = avg_price_per_m2 * request.area
        
        # Định dạng kết quả trả về
        if tong_gia_du_doan_trieu >= 1000:
            gia_hien_thi = f"{round(tong_gia_du_doan_trieu / 1000, 2)} Tỷ VNĐ"
        else:
            gia_hien_thi = f"{round(tong_gia_du_doan_trieu, 1)} Triệu VNĐ"

        return {
            "status": "success",
            "khu_vuc": request.province,
            "dien_tich_m2": request.area,
            "don_gia_trung_binh_m2": f"{round(avg_price_per_m2, 2)} Triệu/m²",
            "gia_dinh_gia_du_doan": gia_hien_thi,
            "so_luong_tin_tham_khao": len(don_gia_list)
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))