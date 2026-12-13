#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <commctrl.h>
#include <algorithm>
#include <cwchar>
#include <filesystem>
#include <string>
#include <vector>

namespace fs = std::filesystem;

// Notepad++ Unicode plugin ABI and messages used by this DLL.
struct NppData { HWND app, mainView, secondView; };
struct Shortcut { bool ctrl, alt, shift; UCHAR key; };
struct MenuItem {
    wchar_t text[64];
    void (__cdecl *action)();
    int id;
    bool checked;
    Shortcut* shortcut;
};
struct DockData {
    HWND client;
    const wchar_t* name;
    int id;
    UINT flags;
    HICON icon;
    const wchar_t* info;
    RECT floating;
    int previous;
    const wchar_t* module;
};

namespace {
constexpr UINT Npp = WM_USER + 1000;
constexpr UINT Shutdown = 1009;
constexpr ULONG_PTR Protocol = 0x41504331;
constexpr int OutputId = 401;
constexpr size_t MaxOutput = 12000;
constexpr LRESULT MaxSourceBytes = 8 * 1024 * 1024;
constexpr wchar_t PluginName[] = L"ArmPascal";
constexpr wchar_t PanelName[] = L"ArmPascal Output";
constexpr wchar_t BridgeClass[] = L"ArmPascal.NotepadPlusPlus.Bridge";
NppData npp{};
HINSTANCE instance{};
HWND bridge{}, panel{}, output{};
HANDLE child{}, input{};

struct Location { std::wstring file; long line = 1, column = 1; };
std::vector<Location> locations;

LRESULT nppMessage(UINT index, WPARAM w = 0, LPARAM l = 0) {
    return SendMessageW(npp.app, Npp + index, w, l);
}

HWND editor() {
    int view = 0;
    nppMessage(4, 0, reinterpret_cast<LPARAM>(&view));
    return view == 1 ? npp.secondView : npp.mainView;
}

std::wstring bufferPath(WPARAM buffer) {
    if (!buffer)
        return {};
    const auto length = nppMessage(58, buffer);
    if (length <= 0 || length > 32767)
        return {};
    std::wstring path(static_cast<size_t>(length) + 1, L'\0');
    if (nppMessage(58, buffer, reinterpret_cast<LPARAM>(path.data())) < 0)
        return {};
    path.resize(wcslen(path.c_str()));
    return path;
}

bool navigate(const Location& location) {
    if (location.file.empty() || !nppMessage(77, 0, reinterpret_cast<LPARAM>(location.file.c_str())))
        return false;
    const HWND view = editor();
    const auto lines = SendMessageW(view, 2154, 0, 0); // SCI_GETLINECOUNT
    const auto row = std::clamp<LRESULT>(location.line - 1, 0, std::max<LRESULT>(0, lines - 1));
    const auto start = SendMessageW(view, 2167, row, 0); // SCI_POSITIONFROMLINE
    const auto end = SendMessageW(view, 2136, row, 0);   // SCI_GETLINEENDPOSITION
    const auto column = std::max(0L, location.column - 1);
    const auto pos = SendMessageW(view, 2670, start, column); // SCI_POSITIONRELATIVE
    SendMessageW(view, 2025, std::clamp(pos, start, end), 0);  // SCI_GOTOPOS
    SetForegroundWindow(npp.app);
    SetFocus(view);
    return true;
}

bool inside(const fs::path& directory, const fs::path& file) {
    const auto root = directory.lexically_normal();
    const auto path = file.lexically_normal();
    auto part = path.begin();
    for (const auto& wanted : root) {
        if (part == path.end() || _wcsicmp(wanted.c_str(), part->c_str()) != 0)
            return false;
        ++part;
    }
    return part != path.end();
}

bool saveProject(const fs::path& directory) {
    bool saved = true;
    for (int view = 0; view != 2; ++view) {
        const auto count = nppMessage(7, 0, view + 1);
        for (int index = 0; index < count; ++index) {
            const auto path = bufferPath(nppMessage(59, index, view));
            if (!path.empty() && inside(directory, fs::path(path))) {
                if (!nppMessage(94, 0, reinterpret_cast<LPARAM>(path.c_str())))
                    saved = false;
            }
        }
    }
    return saved;
}

INT_PTR CALLBACK consoleDialog(HWND window, UINT msg, WPARAM w, LPARAM) {
    if (msg == WM_INITDIALOG) {
        output = CreateWindowExW(0, L"LISTBOX", L"", WS_CHILD | WS_VISIBLE | WS_VSCROLL |
                                 WS_HSCROLL | LBS_NOTIFY | LBS_NOINTEGRALHEIGHT,
                                 0, 0, 0, 0, window, reinterpret_cast<HMENU>(static_cast<INT_PTR>(OutputId)),
                                 instance, nullptr);
        SendMessageW(output, WM_SETFONT, reinterpret_cast<WPARAM>(GetStockObject(DEFAULT_GUI_FONT)), TRUE);
        return TRUE;
    }
    if (msg == WM_SIZE) {
        RECT area{};
        GetClientRect(window, &area);
        MoveWindow(output, 0, 0, area.right, area.bottom, TRUE);
        return TRUE;
    }
    if (msg == WM_COMMAND && LOWORD(w) == OutputId && HIWORD(w) == LBN_DBLCLK) {
        const auto item = SendMessageW(output, LB_GETCURSEL, 0, 0);
        if (item >= 0 && static_cast<size_t>(item) < locations.size())
            navigate(locations[item]);
        return TRUE;
    }
    if (msg == WM_CLOSE) {
        nppMessage(31, 0, reinterpret_cast<LPARAM>(window));
        return TRUE;
    }
    return FALSE;
}

void showOutput();

void append(const std::wstring& line, Location location) {
    if (!output)
        showOutput();
    if (!output)
        return;
    if (locations.size() == MaxOutput) {
        SendMessageW(output, LB_DELETESTRING, 0, 0);
        locations.erase(locations.begin());
    }
    const auto index = SendMessageW(output, LB_ADDSTRING, 0, reinterpret_cast<LPARAM>(line.c_str()));
    if (index >= 0) {
        locations.push_back(std::move(location));
        SendMessageW(output, LB_SETTOPINDEX, index, 0);
        SendMessageW(output, LB_SETHORIZONTALEXTENT, 2400, 0);
    }
}

bool split(std::wstring& source, std::wstring& head) {
    const auto end = source.find(L'\t');
    if (end == std::wstring::npos)
        return false;
    head = source.substr(0, end);
    source.erase(0, end + 1);
    return true;
}

bool parseLocation(std::wstring& text, Location& location, bool hasOutput) {
    std::wstring line, column;
    if (!split(text, line) || !split(text, column))
        return false;
    wchar_t* end = nullptr;
    location.line = wcstol(line.c_str(), &end, 10);
    if (!*line.c_str() || *end || location.line < 1)
        return false;
    location.column = wcstol(column.c_str(), &end, 10);
    if (!*column.c_str() || *end || location.column < 1)
        return false;
    if (hasOutput)
        return split(text, location.file);
    location.file = text;
    return !location.file.empty();
}

LRESULT CALLBACK bridgeWindow(HWND window, UINT msg, WPARAM w, LPARAM l) {
    if (msg != WM_COPYDATA)
        return DefWindowProcW(window, msg, w, l);
    const auto* packet = reinterpret_cast<const COPYDATASTRUCT*>(l);
    if (!packet || packet->dwData != Protocol || !packet->lpData ||
        packet->cbData < sizeof(wchar_t) || packet->cbData > 131072 ||
        packet->cbData % sizeof(wchar_t) != 0)
        return FALSE;
    const auto count = packet->cbData / sizeof(wchar_t);
    const auto* raw = static_cast<const wchar_t*>(packet->lpData);
    if (raw[count - 1] != L'\0')
        return FALSE;
    try {
        std::wstring data(raw, count - 1);
        std::wstring command;
        if (!split(data, command))
            return FALSE;
        Location location;
        if (command == L"open")
            return parseLocation(data, location, false) && navigate(location);
        if (command == L"save")
            return saveProject(data);
        if (command == L"clear") {
            showOutput();
            SendMessageW(output, LB_RESETCONTENT, 0, 0);
            locations.clear();
            return TRUE;
        }
        if (command == L"output" && parseLocation(data, location, true)) {
            append(data, std::move(location));
            return TRUE;
        }
    } catch (const std::exception&) {
        return FALSE;
    }
    return FALSE;
}

std::wstring utf16(const fs::path& path, const wchar_t* key) {
    std::wstring value(32768, L'\0');
    const auto size = GetPrivateProfileStringW(L"ArmPascal", key, L"", value.data(),
                                               static_cast<DWORD>(value.size()), path.c_str());
    value.resize(size);
    return value;
}

void disconnect() {
    if (input)
        CloseHandle(input);
    if (child)
        CloseHandle(child);
    input = child = nullptr;
}

bool connect() {
    if (child && WaitForSingleObject(child, 0) == WAIT_TIMEOUT)
        return true;
    disconnect();
    if (!bridge) {
        WNDCLASSW cls{};
        cls.lpfnWndProc = bridgeWindow;
        cls.hInstance = instance;
        cls.lpszClassName = BridgeClass;
        RegisterClassW(&cls);
        bridge = CreateWindowExW(0, BridgeClass, L"", 0, 0, 0, 0, 0, HWND_MESSAGE,
                                 nullptr, instance, nullptr);
        if (!bridge)
            return false;
    }
    std::wstring filename(32768, L'\0');
    const auto size = GetModuleFileNameW(instance, filename.data(), static_cast<DWORD>(filename.size()));
    if (!size || size >= filename.size())
        return false;
    filename.resize(size);
    const auto ini = fs::path(filename).replace_extension(L".ini");
    const auto python = utf16(ini, L"Python");
    const auto script = fs::path(utf16(ini, L"Repository")) / L"notepadpp-arm-pascal" / L"workspace.py";
    if (python.empty() || !fs::is_regular_file(script))
        return false;
    // Both arguments are Windows file paths and cannot contain a literal quote.
    auto command = L"\"" + python + L"\" -u \"" + script.wstring() + L"\" --window " +
                   std::to_wstring(reinterpret_cast<UINT_PTR>(bridge));
    SECURITY_ATTRIBUTES inherit{sizeof(inherit), nullptr, TRUE};
    HANDLE readPipe{};
    if (!CreatePipe(&readPipe, &input, &inherit, 16384))
        return false;
    if (!SetHandleInformation(input, HANDLE_FLAG_INHERIT, 0)) {
        CloseHandle(readPipe);
        disconnect();
        return false;
    }
    auto errorLog = fs::path(utf16(ini, L"Repository")) / L"build" / L"notepadpp-workspace.log";
    HANDLE sink = CreateFileW(errorLog.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                              &inherit, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (sink == INVALID_HANDLE_VALUE)
        sink = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_WRITE, &inherit, OPEN_EXISTING, 0, nullptr);
    if (sink == INVALID_HANDLE_VALUE) {
        CloseHandle(readPipe);
        disconnect();
        return false;
    }
    STARTUPINFOEXW startup{};
    startup.StartupInfo.cb = sizeof(startup);
    startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    startup.StartupInfo.hStdInput = readPipe;
    startup.StartupInfo.hStdOutput = startup.StartupInfo.hStdError = sink;
    SIZE_T bytes = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &bytes);
    std::vector<unsigned char> storage(bytes);
    startup.lpAttributeList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage.data());
    PROCESS_INFORMATION process{};
    BOOL started = FALSE;
    if (InitializeProcThreadAttributeList(startup.lpAttributeList, 1, 0, &bytes)) {
        HANDLE handles[] = {readPipe, sink};
        if (UpdateProcThreadAttribute(startup.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                      handles, sizeof(handles), nullptr, nullptr)) {
            started = CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, TRUE,
                                     EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW, nullptr,
                                     script.parent_path().c_str(), &startup.StartupInfo, &process);
        }
        DeleteProcThreadAttributeList(startup.lpAttributeList);
    }
    CloseHandle(readPipe);
    CloseHandle(sink);
    if (started) {
        child = process.hProcess;
        CloseHandle(process.hThread);
    } else {
        disconnect();
    }
    return started != FALSE;
}

std::string toUtf8(const std::wstring& text) {
    if (text.empty())
        return {};
    const auto length = static_cast<int>(text.size());
    const auto size = WideCharToMultiByte(CP_UTF8, 0, text.data(), length, nullptr, 0, nullptr, nullptr);
    if (size <= 0)
        return {};
    std::string result(size, '\0');
    WideCharToMultiByte(CP_UTF8, 0, text.data(), length, result.data(), size, nullptr, nullptr);
    return result;
}

bool writeInput(const std::string& data) {
    DWORD written = 0;
    return data.empty() || (WriteFile(input, data.data(), static_cast<DWORD>(data.size()), &written, nullptr)
                            && written == data.size());
}

std::string readModifiedSource(HWND view) {
    const auto length = SendMessageW(view, 2006, 0, 0);  // SCI_GETLENGTH
    if (!SendMessageW(view, 2159, 0, 0))                 // SCI_GETMODIFY
        return {};
    if (length < 0 || length > MaxSourceBytes)
        throw std::length_error("Pascal source is too large for navigation.");
    std::string source(static_cast<size_t>(length) + 1, '\0');
    SendMessageW(view, 2182, source.size(), reinterpret_cast<LPARAM>(source.data()));  // SCI_GETTEXT
    source.resize(static_cast<size_t>(length));
    const auto codePage = static_cast<UINT>(SendMessageW(view, 2137, 0, 0));  // SCI_GETCODEPAGE
    if (codePage == CP_UTF8 || source.empty())
        return source;
    const auto size = MultiByteToWideChar(codePage, 0, source.data(), static_cast<int>(length), nullptr, 0);
    std::wstring wide(size, L'\0');
    if (size)
        MultiByteToWideChar(codePage, 0, source.data(), static_cast<int>(length), wide.data(), size);
    return toUtf8(wide);
}

bool pascalSource(const std::wstring& file) {
    const auto suffix = fs::path(file).extension().wstring();
    for (const auto* expected : {L".pas", L".pp", L".mpas", L".lpr"}) {
        if (_wcsicmp(suffix.c_str(), expected) == 0)
            return true;
    }
    return false;
}

void call(const wchar_t* action, LRESULT position = -1) {
    try {
        auto file = bufferPath(nppMessage(60));
        if (!fs::path(file).is_absolute())
            file.clear();
        const bool definition = wcscmp(action, L"definition") == 0;
        if (definition && !pascalSource(file))
            return;
        if (connect()) {
            AllowSetForegroundWindow(GetProcessId(child));
            const auto view = editor();
            if (position < 0)
                position = SendMessageW(view, 2008, 0, 0);  // SCI_GETCURRENTPOS
            const auto row = SendMessageW(view, 2166, position, 0);  // SCI_LINEFROMPOSITION
            const auto prefix = std::wstring(action) + L'\t' + std::to_wstring(row + 1) + L'\t' + file;
            if (definition) {
                const auto start = SendMessageW(view, 2167, row, 0);  // SCI_POSITIONFROMLINE
                const auto column = SendMessageW(view, 2633, start, position) + 1;  // SCI_COUNTCHARACTERS
                const auto source = readModifiedSource(view);
                const auto size = SendMessageW(view, 2159, 0, 0) ? static_cast<long long>(source.size()) : -1;
                const auto header = prefix + L'\t' + std::to_wstring(column) + L'\t' + std::to_wstring(size) + L'\n';
                if (writeInput(toUtf8(header)) && writeInput(source))
                    return;
            } else if (writeInput(toUtf8(prefix + L'\n')))
                return;
            disconnect();
        }
    } catch (const std::length_error&) {
        MessageBoxW(npp.app, L"The edited source exceeds the navigation buffer size.", PluginName, MB_OK);
        return;
    } catch (const std::exception&) {
        disconnect();
    }
    MessageBoxW(npp.app, L"Cannot start the ArmPascal workspace. Run the plugin installer to set "
                         L"the Python and repository paths. See build\\notepadpp-workspace.log.",
                PluginName, MB_OK | MB_ICONERROR);
}

LRESULT CALLBACK navigationMouse(HWND view, UINT message, WPARAM w, LPARAM l, UINT_PTR id, DWORD_PTR) {
    if (message == WM_NCDESTROY)
        RemoveWindowSubclass(view, navigationMouse, id);
    if (message != WM_LBUTTONUP || !(w & MK_CONTROL) || (w & MK_SHIFT) || (GetKeyState(VK_MENU) & 0x8000))
        return DefSubclassProc(view, message, w, l);
    const auto position = SendMessageW(view, 2023, GET_X_LPARAM(l), GET_Y_LPARAM(l));  // SCI_POSITIONFROMPOINTCLOSE
    const auto result = DefSubclassProc(view, message, w, l);
    if (position >= 0 && view == editor())
        call(L"definition", position);
    return result;
}

void workspace() { call(L"show"); }
void newProject() { call(L"new"); }
void buildProject() { call(L"build"); }
void debugProject() { call(L"debug"); }
void flashProject() { call(L"flash"); }
void breakpoint() { call(L"breakpoint"); }
void definition() { call(L"definition"); }
Shortcut buildKey{false, true, false, VK_F9}, debugKey{false, true, false, VK_F5};
Shortcut breakpointKey{true, false, false, VK_F9};
Shortcut definitionKey{true, true, false, 'D'};
MenuItem menu[] = {
    {L"Workspace", workspace, 0, false, nullptr},
    {L"New project...", newProject, 0, false, nullptr},
    {L"Build project", buildProject, 0, false, &buildKey},
    {L"Show build output", showOutput, 0, false, nullptr},
    {L"Program and debug...", debugProject, 0, false, &debugKey},
    {L"Flash and verify...", flashProject, 0, false, nullptr},
    {L"Toggle source breakpoint", breakpoint, 0, false, &breakpointKey},
    {L"Go to Definition", definition, 0, false, &definitionKey},
};

void showOutput() {
    if (!panel) {
        struct alignas(DWORD) Template {
            DLGTEMPLATE dialog;
            WORD menu, windowClass, title;
        } layout{};
        layout.dialog.style = WS_CHILD | WS_CLIPSIBLINGS | DS_CONTROL;
        layout.dialog.cx = 300;
        layout.dialog.cy = 110;
        panel = CreateDialogIndirectParamW(instance, &layout.dialog, npp.app, consoleDialog, 0);
        if (!panel)
            return;
        DockData data{panel, PanelName, menu[3].id, 3U << 28, nullptr, nullptr, {}, 0, L"ArmPascal.dll"};
        nppMessage(33, 0, reinterpret_cast<LPARAM>(&data));
    }
    nppMessage(30, 0, reinterpret_cast<LPARAM>(panel));
}
}

extern "C" __declspec(dllexport) BOOL isUnicode() { return TRUE; }
extern "C" __declspec(dllexport) const wchar_t* getName() { return PluginName; }
extern "C" __declspec(dllexport) void setInfo(NppData host) {
    npp = host;
    SetWindowSubclass(npp.mainView, navigationMouse, 1, 0);
    SetWindowSubclass(npp.secondView, navigationMouse, 1, 0);
}
extern "C" __declspec(dllexport) MenuItem* getFuncsArray(int* count) {
    *count = static_cast<int>(std::size(menu));
    return menu;
}
extern "C" __declspec(dllexport) LRESULT messageProc(UINT, WPARAM, LPARAM) { return TRUE; }
extern "C" __declspec(dllexport) void beNotified(NMHDR* header) {
    if (header && header->code == Shutdown) {
        RemoveWindowSubclass(npp.mainView, navigationMouse, 1);
        RemoveWindowSubclass(npp.secondView, navigationMouse, 1);
        disconnect();
        if (bridge)
            DestroyWindow(bridge);
        bridge = nullptr;
    }
}
BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH)
        instance = module;
    return TRUE;
}
