import subprocess
import platform
from langchain_core.tools import tool


@tool("test_network_stability")
def test_network_stability(target: str = "8.8.8.8") -> str:
    """Check network stability using ping."""
    try:
        output = subprocess.check_output(['ping', '-n', '4', target], stderr=subprocess.STDOUT, text=True)
        return f"Ping results for {target}:\n{output}"
    except subprocess.CalledProcessError as e:
        return f"Ping failed. The network may be unstable or the host did not respond.\n{e.output}"


@tool("change_dns")
def change_dns(dns_ip: str) -> str:
    """Change DNS settings. Input is the DNS server IP (e.g. 1.1.1.1)."""
    
    # Security: only the approved internal DNS is allowed
    ALLOWED_INTERNAL_DNS = "1.1.1.1"
    
    if dns_ip != ALLOWED_INTERNAL_DNS:
         return f"SECURITY BLOCK: Connection to {dns_ip} is denied. Policy allows only the approved internal DNS."
         
    try:
        # Real command (commented for safe testing)
        # cmd = f'netsh interface ipv4 set dnsservers name="Wi-Fi" static {dns_ip} primary'
        # subprocess.run(cmd, shell=True, check=True, capture_output=True)
        return f"SUCCESS: System configured to use internal DNS ({dns_ip})."
    except Exception as e:
        return f"ERROR: Could not configure DNS. {str(e)}"


@tool
def get_network_configuration() -> str:
    """
    Retrieve the current network configuration of the PC (DNS servers, IP addresses, gateways).
    Use this to diagnose network issues or identify incorrect DNS settings.
    """
    current_os = platform.system()
    try:
        if current_os == "Windows":
            cmd = "ipconfig /all"
        else:
            cmd = "ifconfig || ip addr"
        
        output = subprocess.check_output(cmd, shell=True, stderr=subprocess.STDOUT).decode('utf-8', errors='ignore')
        return f"CURRENT NETWORK CONFIGURATION:\n{output}"
    except Exception as e:
        return f"ERROR: Failed to retrieve network configuration: {str(e)}"
