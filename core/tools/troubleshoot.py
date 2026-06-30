import os
import shutil
import platform
import subprocess
from langchain_core.tools import tool

# Bilingual troubleshooting guides for common IT Helpdesk issues not requiring admin rights
GUIDES = {
    "audio": """### Hướng dẫn khắc phục sự cố Âm thanh (Audio Troubleshooting Guide)

**Tiếng Việt:**
1. **Kiểm tra kết nối vật lý**: Đảm bảo giắc cắm tai nghe/loa đã được cắm chặt, hoặc kết nối Bluetooth đã được bật và ghép đôi đúng thiết bị.
2. **Kiểm tra nút Tắt tiếng (Mute)**: Nhấp vào biểu tượng loa ở góc phải màn hình dưới thanh tác vụ để đảm bảo âm lượng không bị tắt hoặc quá nhỏ.
3. **Chọn thiết bị đầu ra chính xác**:
   - Nhấp chuột phải vào biểu tượng Loa -> Chọn **Sound settings**.
   - Tại mục **Output**, chọn đúng tên thiết bị loa hoặc tai nghe bạn đang dùng.
4. **Chạy Trình khắc phục sự cố âm thanh**:
   - Vào **Settings** (Win + I) -> **System** -> **Troubleshoot** -> **Other troubleshooters**.
   - Nhấp **Run** cạnh mục **Audio** và làm theo hướng dẫn trên màn hình.

**English:**
1. **Check physical connections**: Ensure headphones/speakers are fully plugged in, or Bluetooth is turned on and paired with the correct device.
2. **Check Mute status**: Click the speaker icon in the bottom right corner of the taskbar. Make sure the volume is not muted or set too low.
3. **Select correct output device**:
   - Right-click the Speaker icon -> select **Sound settings**.
   - Under the **Output** section, choose the correct speaker or headphone device.
4. **Run Audio Troubleshooter**:
   - Go to **Settings** (Win + I) -> **System** -> **Troubleshoot** -> **Other troubleshooters**.
   - Click **Run** next to **Audio** and follow the on-screen steps.
""",
    "slow_pc": """### Hướng dẫn khắc phục máy tính chậm/lag (Slow PC Troubleshooting Guide)

**Tiếng Việt:**
1. **Khởi động lại máy tính**: Nhấp vào Start -> Power -> **Restart**. Việc này giải phóng bộ nhớ RAM bị rò rỉ và khởi động lại các tiến trình bị lỗi.
2. **Đóng ứng dụng nặng bằng Task Manager**:
   - Nhấn **Ctrl + Shift + Esc** để mở Task Manager.
   - Nhấp vào cột **Memory** hoặc **CPU** để xem ứng dụng nào đang chiếm tài nguyên nhiều nhất (ví dụ: Google Chrome, Edge).
   - Nhấp chuột phải vào ứng dụng không cần thiết -> Chọn **End Task**.
3. **Dọn dẹp File tạm thời (Temp files)**:
   - Bạn có thể yêu cầu Agent này dọn dẹp tự động bằng cách nói: *"dọn dẹp file tạm"* hoặc *"chạy clear_temp_files"*.
   - Hoặc làm thủ công: Nhấn **Win + R**, gõ `%temp%` -> nhấn Enter. Nhấn **Ctrl + A** rồi **Delete** (nhấn Skip nếu có file đang mở).
4. **Kiểm tra dung lượng đĩa trống**: Đảm bảo ổ đĩa hệ thống (ổ C:) còn trống ít nhất 10-15% tổng dung lượng.

**English:**
1. **Restart your computer**: Click Start -> Power -> **Restart**. This clears leaked RAM and restarts buggy background processes.
2. **Close heavy applications via Task Manager**:
   - Press **Ctrl + Shift + Esc** to open Task Manager.
   - Click the **Memory** or **CPU** column header to sort and identify resource-heavy apps (e.g. Chrome, Edge).
   - Right-click unnecessary apps and choose **End Task**.
3. **Clean temporary files**:
   - You can request this Agent to clean them automatically by typing: *"clean temp files"* or *"run clear_temp_files"*.
   - Or do it manually: Press **Win + R**, type `%temp%` -> press Enter. Press **Ctrl + A** and hit **Delete** (click Skip for files currently in use).
4. **Check free disk space**: Ensure the system drive (C:) has at least 10-15% free space remaining.
""",
    "network": """### Hướng dẫn khắc phục kết nối mạng/Wi-Fi (Network/Wi-Fi Troubleshooting Guide)

**Tiếng Việt:**
1. **Kiểm tra Wi-Fi và Chế độ máy bay**: Đảm bảo nút Wi-Fi trên máy tính được bật và **Airplane mode** được tắt.
2. **Quên mạng Wi-Fi và kết nối lại**:
   - Vào **Settings** -> **Network & Internet** -> **Wi-Fi** -> **Manage known networks**.
   - Chọn mạng đang gặp sự cố -> Chọn **Forget**.
   - Kết nối lại mạng đó và nhập lại mật khẩu.
3. **Chạy Sửa mạng tự động của Agent**:
   - Yêu cầu Agent chạy tự động bằng cách viết: *"sửa mạng"* hoặc *"chạy run_quick_network_repair"*.
   - Việc này sẽ tự động xóa bộ đệm DNS (`flushdns`) và làm mới lại địa chỉ IP mạng.
4. **Chạy Trình khắc phục sự cố mạng của Windows**:
   - Nhấp chuột phải vào biểu tượng mạng trên thanh tác vụ -> Chọn **Troubleshoot problems**.

**English:**
1. **Check Wi-Fi & Airplane Mode**: Ensure Wi-Fi is toggled ON and **Airplane mode** is turned OFF.
2. **Forget and reconnect to Wi-Fi**:
   - Go to **Settings** -> **Network & Internet** -> **Wi-Fi** -> **Manage known networks**.
   - Select the Wi-Fi network -> click **Forget**.
   - Re-select the network and enter the password again.
3. **Run Automatic Network Repair**:
   - Ask the Agent to run repair by saying: *"repair network"* or *"run run_quick_network_repair"*.
   - This automatically flushes the DNS cache and renews your network IP address.
4. **Run Windows Network Troubleshooter**:
   - Right-click the network icon in the taskbar -> Select **Troubleshoot problems**.
""",
    "printer": """### Hướng dẫn khắc phục sự cố Máy in (Printer Troubleshooting Guide)

**Tiếng Việt:**
1. **Kiểm tra kết nối vật lý**: Đảm bảo máy in đã bật nguồn, có đủ giấy, mực và cáp kết nối USB được cắm chặt (hoặc kết nối Wi-Fi cùng mạng với máy tính).
2. **Hủy lệnh in bị kẹt trong hàng đợi (Print Queue)**:
   - Vào **Control Panel** -> **Devices and Printers** (hoặc Settings -> Printers & Scanners).
   - Nhấp đúp vào máy in của bạn -> Cửa sổ hàng đợi in sẽ mở ra.
   - Nhấp chuột phải vào lệnh in bị lỗi -> chọn **Cancel** (hoặc vào menu Printer -> **Cancel All Documents**).
3. **Đặt làm máy in mặc định (Default Printer)**:
   - Vào Settings -> Printers & Scanners -> Chọn máy in đang sử dụng -> Nhấp **Set as default**.
4. **Khởi động lại máy in**: Tắt nguồn máy in, đợi 10 giây, sau đó bật lại để làm sạch bộ nhớ tạm thời của máy in.

**English:**
1. **Check physical printer status**: Verify the printer is powered on, has paper, ink/toner, and the USB cable is connected (or connected to the same Wi-Fi network).
2. **Clear stuck print jobs in queue**:
   - Go to **Control Panel** -> **Devices and Printers** (or Settings -> Printers & Scanners).
   - Double-click your printer to open the print queue window.
   - Right-click the stuck print job -> select **Cancel** (or click Printer menu -> **Cancel All Documents**).
3. **Set as Default Printer**:
   - Go to Settings -> Printers & Scanners -> Click your printer -> Click **Set as default**.
4. **Power cycle the printer**: Turn off the printer, wait 10 seconds, and turn it back on to clear internal printer memory.
""",
    "keyboard_mouse": """### Hướng dẫn khắc phục Chuột/Bàn phím không phản hồi (Keyboard & Mouse Troubleshooting Guide)

**Tiếng Việt:**
1. **Kiểm tra Nguồn & Pin**: Đối với thiết bị không dây, hãy kiểm tra xem công tắc bật nguồn dưới thiết bị đã bật chưa và thay pin mới nếu cần.
2. **Đổi cổng cắm USB**: Rút đầu thu USB (dongle) hoặc dây cắm ra, thử cắm trực tiếp vào cổng USB khác trên máy tính (ưu tiên cổng phía sau thùng máy đối với máy tính bàn).
3. **Vệ sinh cảm biến và phím**: Lau sạch mắt đọc cảm biến quang học dưới chuột bằng tăm bông và thổi bụi bẩn bám kẹt trong các kẽ phím.
4. **Thử trên máy tính khác**: Cắm thiết bị sang máy tính khác xem có hoạt động không để xác định xem lỗi thuộc về thiết bị hay do hệ điều hành của máy hiện tại.

**English:**
1. **Check Power & Battery**: For wireless devices, ensure the power switch is toggled ON, and replace the batteries with fresh ones if needed.
2. **Change USB ports**: Unplug the USB connector or receiver, and plug it into a different USB port directly on the PC (prefer rear ports for desktop computers).
3. **Clean sensors and keys**: Wipe the optical sensor under the mouse with a cotton swab and blow out any dust trapped inside keycaps.
4. **Test on another computer**: Connect the device to another PC to verify whether it's a hardware failure or a software issue on the local PC.
""",
    "browser": """### Hướng dẫn khắc phục sự cố Trình duyệt Web (Web Browser Troubleshooting Guide)

**Tiếng Việt:**
1. **Xóa Lịch sử duyệt web & Cache**:
   - Trên Chrome/Edge/Firefox: Nhấn **Ctrl + Shift + Delete**.
   - Chọn khoảng thời gian **All time** (Mọi lúc).
   - Tích chọn **Cached images and files** và **Cookies and other site data**.
   - Nhấn **Clear data** (Xóa dữ liệu) và khởi động lại trình duyệt.
2. **Mở tab ẩn danh (Incognito / InPrivate)**:
   - Nhấn **Ctrl + Shift + N** (hoặc **Ctrl + Shift + P** trên Firefox).
   - Thử truy cập trang web. Nếu vào được bình thường, nguyên nhân có thể do một Tiện ích mở rộng (Extension) của bạn đang bị lỗi.
3. **Tắt các Tiện ích mở rộng (Extensions) gây xung đột**:
   - Vào cài đặt tiện ích của trình duyệt (ví dụ: gõ `chrome://extensions` vào thanh địa chỉ).
   - Tắt tạm thời các extension (đặc biệt là trình chặn quảng cáo, VPN) để kiểm tra.
4. **Kiểm tra Ngày giờ hệ thống**: Đảm bảo ngày giờ trên máy tính của bạn là chính xác. Thời gian sai lệch sẽ gây lỗi chứng chỉ bảo mật SSL, chặn bạn truy cập hầu hết các trang web.

**English:**
1. **Clear Browser Cache and Cookies**:
   - In Chrome/Edge/Firefox, press **Ctrl + Shift + Delete**.
   - Select Time range: **All time**.
   - Check **Cached images and files** and **Cookies and other site data**.
   - Click **Clear data** and restart the browser.
2. **Use Private / Incognito window**:
   - Press **Ctrl + Shift + N** (or **Ctrl + Shift + P** in Firefox).
   - Try accessing the website. If it works, a browser extension is likely causing the issue.
3. **Disable conflicting Extensions**:
   - Open extensions manager (e.g., navigate to `chrome://extensions` in the address bar).
   - Temporarily toggle off extensions (especially ad-blockers or VPN extensions) to see if the issue is resolved.
4. **Check System Clock**: Verify that your PC's date and time are accurate. Discrepancies in system time cause security certificate (SSL) errors, blocking access to websites.
""",
    "outlook": """### Hướng dẫn khắc phục sự cố Outlook/Email (Outlook & Email Troubleshooting Guide)

**Tiếng Việt:**
1. **Kiểm tra trạng thái Kết nối**: Nhìn góc dưới cùng bên phải của Outlook:
   - Nếu hiển thị **WORKING OFFLINE**, vào tab **Send/Receive** ở phía trên thanh công cụ -> click chọn nút **Work Offline** để tắt chế độ ngoại tuyến đi.
   - Trạng thái đúng phải hiển thị là **CONNECTED** (Đã kết nối).
2. **Khởi động lại Outlook bằng cách đóng hoàn toàn tiến trình**:
   - Đóng Outlook. Nhấn **Ctrl + Shift + Esc** để mở Task Manager.
   - Tìm tiến trình `OUTLOOK.EXE`, nhấp chuột phải chọn **End Task**.
   - Mở lại ứng dụng Outlook.
3. **Thử truy cập Email trên trình duyệt (Webmail)**:
   - Đăng nhập vào hòm thư công ty qua trang web (Outlook Web App - OWA) để kiểm tra xem hệ thống máy chủ email của công ty có hoạt động bình thường không.
4. **Dọn dẹp dung lượng hòm thư**: Nhấp chuột phải vào thư mục **Deleted Items** -> chọn **Empty Folder** để dọn dẹp bộ nhớ hòm thư của bạn nếu bị đầy.

**English:**
1. **Check Connection Status**: Look at the bottom right corner of Outlook:
   - If it shows **WORKING OFFLINE**, go to the **Send/Receive** tab -> click the **Work Offline** button to disable offline mode.
   - The status should change to **CONNECTED**.
2. **Close and Restart Outlook completely**:
   - Close Outlook. Press **Ctrl + Shift + Esc** to open Task Manager.
   - Find the `OUTLOOK.EXE` process, right-click, and select **End Task**.
   - Reopen Outlook.
3. **Test with Webmail**:
   - Sign in to your corporate email via browser (Outlook Web App - OWA) to verify if the enterprise mail server itself is running correctly.
4. **Clean up Mailbox space**: Right-click the **Deleted Items** folder and select **Empty Folder** to free up mailbox storage if it is full.
"""
}


@tool("get_troubleshooting_guide")
def get_troubleshooting_guide(issue_type: str) -> str:
    """Provides a step-by-step troubleshooting guide for common IT problems that DO NOT require administrator privileges.
    Supported issue_type values: 'audio', 'slow_pc', 'network', 'printer', 'keyboard_mouse', 'browser', 'outlook'."""
    issue_type = (issue_type or "").strip().lower()
    if issue_type in GUIDES:
        return GUIDES[issue_type]
    
    # Fallback list of options
    supported_list = ", ".join(f"'{k}'" for k in GUIDES.keys())
    return (
        f"Unknown issue type '{issue_type}'. "
        f"Supported types are: {supported_list}. "
        "Please provide one of these supported types."
    )


@tool("clear_temp_files")
def clear_temp_files() -> str:
    """Safely clears the current user's temporary files to free up disk space and improve system performance.
    This is a safe, non-admin command that can resolve slow PC and low disk space issues."""
    temp_dir = os.environ.get('TEMP') or os.environ.get('TMP')
    if not temp_dir or not os.path.exists(temp_dir):
        return "ERROR: Could not locate the system TEMP directory."
    
    success_count = 0
    error_count = 0
    freed_bytes = 0
    
    # Iterate and safely delete files
    for root, dirs, files in os.walk(temp_dir, topdown=False):
        for name in files:
            file_path = os.path.join(root, name)
            try:
                size = os.path.getsize(file_path)
                os.remove(file_path)
                freed_bytes += size
                success_count += 1
            except Exception:
                # Normal behavior: skip files currently locked/in use
                error_count += 1
        for name in dirs:
            dir_path = os.path.join(root, name)
            try:
                shutil.rmtree(dir_path)
                success_count += 1
            except Exception:
                error_count += 1
                
    freed_mb = round(freed_bytes / (1024 * 1024), 2)
    return (
        f"TEMP CLEANUP RESULTS:\n"
        f"- Temp Directory: {temp_dir}\n"
        f"- Successfully deleted files/folders: {success_count}\n"
        f"- Skipped (locked or in-use): {error_count}\n"
        f"- Disk space freed: {freed_mb} MB"
    )


@tool("run_quick_network_repair")
def run_quick_network_repair() -> str:
    """Executes safe, non-admin Windows commands to repair and refresh the network connection.
    This runs 'ipconfig /flushdns' and attempts 'ipconfig /release' then 'ipconfig /renew'."""
    current_os = platform.system()
    if current_os != "Windows":
        return (
            "NETWORK REPAIR LOGS (Non-Windows System):\n"
            "- Step 1: DNS Cache Flush: dscacheutil -flushcache (Simulated)\n"
            "- Step 2: Renew DHCP lease: ipconfig set en0 DHCP (Simulated)\n"
            "SUCCESS: Network repair steps simulated successfully."
        )
    
    logs = ["NETWORK REPAIR EXECUTION LOGS:"]
    
    # 1. Flush DNS
    try:
        res = subprocess.run("ipconfig /flushdns", shell=True, capture_output=True, text=True, timeout=5)
        stdout_str = res.stdout.strip() if res.stdout else ""
        stderr_str = res.stderr.strip() if res.stderr else ""
        logs.append(f"Step 1 (Flush DNS):\n{stdout_str or stderr_str or 'Done'}")
    except Exception as e:
        logs.append(f"Step 1 (Flush DNS) failed: {str(e)}")
        
    # 2. Release & Renew IP
    try:
        cmd = "ipconfig /release && ipconfig /renew"
        res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
        stdout_str = res.stdout.strip() if res.stdout else ""
        stderr_str = res.stderr.strip() if res.stderr else ""
        logs.append(f"Step 2 (IP Release & Renew):\n{stdout_str or stderr_str or 'Done'}")
    except Exception as e:
        logs.append(f"Step 2 (IP Release & Renew) failed or timed out: {str(e)}")
        
    return "\n\n".join(logs)
