// SPDX-License-Identifier: Apache-2.0
// UAC boundary: no configuration files, secrets, paths or arbitrary arguments.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

var coreHash string // injected from the exact audited core in build.ps1

func main() { os.Exit(run()) }

// IP Helper returns a DWORD count followed by MIB_TCPROW_OWNER_PID records.
// Verify the loopback listener belongs to the exact supervised process.
func ownsListener(pid uint32, port uint16) bool {
	const ownerListeners = 3 // TCP_TABLE_OWNER_PID_LISTENER
	query := windows.NewLazySystemDLL("iphlpapi.dll").NewProc("GetExtendedTcpTable")
	size := uint32(65536)
	for attempt := 0; attempt < 3 && size >= 4 && size <= 4<<20; attempt++ {
		buf := make([]byte, size)
		code, _, _ := query.Call(uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&size)), 0, windows.AF_INET, ownerListeners, 0)
		if code == uintptr(windows.ERROR_INSUFFICIENT_BUFFER) {
			continue
		}
		if code != 0 {
			return false
		}
		count := int(binary.LittleEndian.Uint32(buf))
		if count > (len(buf)-4)/24 {
			return false
		}
		for i := 0; i < count; i++ {
			row := buf[4+i*24:]
			if binary.BigEndian.Uint32(row[4:]) == 0x7f000001 && binary.BigEndian.Uint16(row[8:]) == port && binary.LittleEndian.Uint32(row[20:]) == pid {
				return true
			}
		}
		return false
	}
	return false
}

func run() int {
	if len(os.Args) != 5 || !windows.GetCurrentProcessToken().IsElevated() {
		return 10
	}
	pid, err := strconv.ParseUint(os.Args[1], 10, 32)
	if err != nil || pid == 0 {
		return 10
	}
	port, err := strconv.ParseUint(os.Args[2], 10, 16)
	if err != nil || port < 1024 {
		return 10
	}
	ip, err := netip.ParseAddr(os.Args[3])
	if err != nil || !ip.IsGlobalUnicast() || ip.Zone() != "" || ip.Is4In6() {
		return 10
	}
	scope := os.Args[4]
	if scope != "global" && scope != "fixture" {
		return 10
	}
	parent, err := windows.OpenProcess(windows.SYNCHRONIZE|windows.PROCESS_QUERY_LIMITED_INFORMATION, false, uint32(pid))
	if err != nil {
		return 11
	}
	defer windows.CloseHandle(parent)
	self, err := os.Executable()
	if err != nil {
		return 11
	}
	source := filepath.Join(filepath.Dir(self), "sing-box.exe")
	buf := make([]uint16, 32768)
	n := uint32(len(buf))
	if windows.QueryFullProcessImageName(parent, 0, &buf[0], &n) != nil || !strings.EqualFold(windows.UTF16ToString(buf[:n]), source) {
		return 11
	}
	binary, err := os.ReadFile(source)
	if err != nil || fmt.Sprintf("%x", sha256.Sum256(binary)) != coreHash {
		return 12
	}
	// Never execute elevated code from a user-controlled installation directory.
	root, err := windows.KnownFolderPath(windows.FOLDERID_ProgramFiles, 0)
	if err != nil {
		return 13
	}
	dir, err := os.MkdirTemp(root, "Ploom-Tunnel-")
	if err != nil {
		return 13
	}
	defer os.RemoveAll(dir)
	core := filepath.Join(dir, "sing-box.exe")
	if os.WriteFile(core, binary, 0600) != nil {
		return 13
	}
	// Cache only the official DLL. Verify every read before copying to the private directory.
	cache := filepath.Join(root, "Ploom-Wintun-"+dllHash+".dll")
	dll, err := os.ReadFile(cache)
	if err != nil || fmt.Sprintf("%x", sha256.Sum256(dll)) != dllHash {
		ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
		defer cancel()
		dll, err = Fetch(ctx)
		if err != nil {
			return 14
		}
		if f, e := os.OpenFile(cache, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600); e == nil {
			_, _ = f.Write(dll)
			_ = f.Close()
		}
	}
	if os.WriteFile(filepath.Join(dir, "wintun.dll"), dll, 0600) != nil {
		return 13
	}
	if state, _ := windows.WaitForSingleObject(parent, 0); state != uint32(windows.WAIT_TIMEOUT) || !ownsListener(uint32(pid), uint16(port)) {
		return 11
	}
	inbound := map[string]any{"type": "tun", "interface_name": fmt.Sprintf("PloomVPN-%d", pid), "address": []string{"172.29.89.1/30", "fd65:706c:6f6f::1/126"}, "auto_route": true, "mtu": 1400, "stack": "gvisor", "strict_route": true, "route_exclude_address": []string{netip.PrefixFrom(ip, ip.BitLen()).String()}}
	if scope == "fixture" {
		delete(inbound, "strict_route")
		delete(inbound, "route_exclude_address")
		inbound["route_address"] = []string{"192.0.2.90/32"}
		inbound["dns_mode"] = "disabled"
	}
	config, err := json.Marshal(map[string]any{
		"log":       map[string]bool{"disabled": true},
		"inbounds":  []any{inbound},
		"outbounds": []any{map[string]any{"type": "socks", "version": "5", "tag": "provider", "server": "127.0.0.1", "server_port": port}},
		"dns":       map[string]any{"servers": []any{map[string]any{"type": "tls", "tag": "resolver", "server": "9.9.9.9", "server_port": 853, "tls": map[string]any{"enabled": true, "server_name": "dns.quad9.net"}, "detour": "provider"}}},
		"route":     map[string]any{"final": "provider", "auto_detect_interface": true, "rules": []any{map[string]any{"port": 53, "action": "hijack-dns"}}},
	})
	if err != nil {
		return 15
	}
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return 16
	}
	defer windows.CloseHandle(job)
	limits := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	limits.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	if _, err = windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&limits)), uint32(unsafe.Sizeof(limits))); err != nil {
		return 16
	}
	cmd := exec.Command(core, "run", "-c", "stdin")
	cmd.Dir = dir
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: windows.CREATE_NEW_PROCESS_GROUP, HideWindow: true}
	sys, err := windows.GetWindowsDirectory()
	if err != nil {
		return 16
	}
	cmd.Env = []string{"SystemRoot=" + sys, "WINDIR=" + sys, "TEMP=" + dir, "TMP=" + dir}
	input, err := cmd.StdinPipe()
	if err != nil || cmd.Start() != nil {
		return 16
	}
	defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait() }()
	child, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE|windows.SYNCHRONIZE, false, uint32(cmd.Process.Pid))
	if err != nil {
		return 16
	}
	defer windows.CloseHandle(child)
	if windows.AssignProcessToJobObject(job, child) != nil {
		return 16
	}
	if _, err = bytes.NewReader(config).WriteTo(input); err != nil || input.Close() != nil {
		return 16
	}
	// Either process exiting ends the tunnel, including UI/job crashes.
	index, err := windows.WaitForMultipleObjects([]windows.Handle{parent, child}, false, windows.INFINITE)
	if err != nil || index != 0 {
		return 17
	}
	// Allow sing-box to close its adapter before falling back to job termination.
	// Signal only this child's process group, never the user's console.
	kernel := windows.NewLazySystemDLL("kernel32.dll")
	if attached, _, _ := kernel.NewProc("AttachConsole").Call(uintptr(cmd.Process.Pid)); attached != 0 {
		if windows.GenerateConsoleCtrlEvent(windows.CTRL_BREAK_EVENT, uint32(cmd.Process.Pid)) == nil {
			_, _ = windows.WaitForSingleObject(child, 2500)
		}
		kernel.NewProc("FreeConsole").Call()
	}
	return 0
}
