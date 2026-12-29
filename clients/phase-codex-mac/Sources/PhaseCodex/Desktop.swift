import AppKit
import Security

struct Desktop {
    static let identifier = "com.openai.codex"
    let app: URL
    var node: URL { app.appendingPathComponent("Contents/Resources/cua_node/bin/node") }
    var codex: URL { app.appendingPathComponent("Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex") }

    private static func verify(_ file: URL, identifier: String) throws {
        var code: SecStaticCode?
        var requirement: SecRequirement?
        let flags = SecCSFlags(rawValue: 0)
        let rule = "anchor apple generic and certificate leaf[subject.OU] = \"2DC432GLL2\" and identifier \"\(identifier)\""
        guard file.resolvingSymlinksInPath().path == file.path,
              SecRequirementCreateWithString(rule as CFString, flags, &requirement) == errSecSuccess,
              let requirement,
              SecStaticCodeCreateWithPath(file as CFURL, flags, &code) == errSecSuccess,
              let code, SecStaticCodeCheckValidity(code, flags, requirement) == errSecSuccess else {
            throw Problem("未找到可验证的 ChatGPT 组件。请确认已安装带 Codex 的官方 ChatGPT。")
        }
    }

    @MainActor
    static func locate(remote: Bool) async throws -> Desktop {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: identifier) else {
            throw Problem("请先安装带 Codex 的 ChatGPT。")
        }
        let desktop = Desktop(app: url.resolvingSymlinksInPath())
        try await Task.detached {
            try verify(desktop.app, identifier: identifier)
            if remote {
                try verify(desktop.node, identifier: "node")
                try verify(desktop.codex, identifier: "codex")
            }
        }.value
        return desktop
    }

    // No shell, global environment edits or force-quit. Don't open a stale session if the site disconnects.
    @MainActor
    func restart(address: String?, ready: () -> Bool) async throws {
        let failed = Problem("请保存工作并完全退出 ChatGPT，再从助手重试。")
        if let address, !Connection.localAddress(address) { throw failed }
        let running = NSRunningApplication.runningApplications(withBundleIdentifier: Self.identifier)
        guard ready(), running.allSatisfy({ $0.bundleURL?.resolvingSymlinksInPath().path == app.path }) else { throw failed }
        for instance in running where !instance.isTerminated {
            guard instance.terminate() else { throw failed }
        }
        for _ in 0..<150 {
            if running.allSatisfy({ $0.isTerminated }) { break }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        guard ready(), running.allSatisfy({ $0.isTerminated }) else { throw failed }
        let config = NSWorkspace.OpenConfiguration()
        if let address { config.environment = ["CODEX_APP_SERVER_WS_URL": address] }
        _ = try await NSWorkspace.shared.openApplication(at: app, configuration: config)
    }
}

protocol RemoteBridge: AnyObject {
    var running: Bool { get }
    func start(_ session: Connection, desktop: Desktop,
               receive: @escaping @MainActor (RemoteBridge, Connection.Message?) -> Void) throws
    func send(_ reply: [String: Bool]) throws
    func stop()
}

final class Bridge: RemoteBridge {
    private struct Start: Encodable {
        let site, cwd, codex: String
        let device: Device?
    }
    private let process = Process()
    private let input = Pipe()
    private let output = Pipe()
    private let home: URL
    private var stopped = false
    var running: Bool { !stopped && process.isRunning }

    init(home: URL) { self.home = home }

    static func environment(home: URL, source: [String: String]) -> [String: String] {
        // The restarted desktop shares this server: keep what its tasks use (SSH agent, proxy, other providers' keys).
        // Only Node startup overrides, another Codex home and any previous desktop URL stay out, as on Windows.
        var env = source
        for name in ["NODE_OPTIONS", "NODE_PATH", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_USE_ENV_PROXY", "CODEX_HOME",
                     "CODEX_APP_SERVER_WS_URL"] { env[name] = nil }
        env["HOME"] = home.path
        env["LOCALAPPDATA"] = home.appendingPathComponent("Library/Application Support").path
        return env
    }

    func start(_ session: Connection, desktop: Desktop,
               receive: @escaping @MainActor (RemoteBridge, Connection.Message?) -> Void) throws {
        guard let script = Bundle.main.url(forResource: "phase-handoff", withExtension: "mjs") else {
            throw Problem("缺少连接脚本，请重新下载助手。")
        }
        process.executableURL = desktop.node
        process.arguments = [script.path]
        process.currentDirectoryURL = script.deletingLastPathComponent()
        process.environment = Self.environment(home: home, source: ProcessInfo.processInfo.environment)
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        try process.run()
        let stream = output.fileHandleForReading
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            var pending = Data()
            defer {
                DispatchQueue.main.async { [weak self] in
                    if let self { receive(self, nil) }
                }
            }
            var bytes = [UInt8](repeating: 0, count: 8192)
            while true {
                let count = Darwin.read(stream.fileDescriptor, &bytes, 8192)
                if count == -1 && errno == EINTR { continue }
                if count <= 0 { return }
                pending.append(contentsOf: bytes.prefix(count))
                while let index = pending.firstIndex(of: 10) {
                    guard index - pending.startIndex <= 32768,
                          let message = try? JSONDecoder().decode(Connection.Message.self, from: pending[..<index])
                    else { return }
                    pending.removeSubrange(...index)
                    DispatchQueue.main.async { [weak self] in
                        if let self { receive(self, message) }
                    }
                }
                if pending.count > 32768 { return }
            }
        }
        try write(Start(site: session.site.origin, cwd: session.cwd, codex: desktop.codex.path, device: session.device))
    }

    func send(_ reply: [String: Bool]) throws { try write(reply) }

    private func write<T: Encodable>(_ message: T) throws {
        var data = try JSONEncoder().encode(message)
        data.append(10)
        try input.fileHandleForWriting.write(contentsOf: data)
    }

    func stop() {
        if stopped { return }
        stopped = true
        // EOF aborts the WSS session. The shared server stays alive if the desktop is still attached.
        try? input.fileHandleForWriting.close()
    }

    deinit { stop() }
}
