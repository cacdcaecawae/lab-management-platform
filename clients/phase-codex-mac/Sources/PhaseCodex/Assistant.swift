import AppKit
import SwiftUI

@MainActor
final class Assistant: ObservableObject {
    enum Page: Equatable { case local, settings, update }
    @Published var page = Page.local
    @Published var endpoint = ""
    @Published var key = ""
    @Published var reveal = false
    @Published var fast = false
    @Published var origin = "" {
        didSet { if origin != oldValue { lookup?.cancel() } }
    }
    @Published var error = ""
    @Published private(set) var busy = false
    @Published private(set) var pending = false
    @Published private(set) var provider: Provider?
    @Published private(set) var offered: Features = []
    @Published private(set) var binding: DeviceBinding?
    @Published private(set) var session: Connection?

    var show: () -> Void = {}
    var close: () -> Void = {}
    var confirm: (String, String, String) -> Bool = { _, _, _ in false }
    var config: () throws -> ConfigStore = ConfigStore.current
    var browse: (URL) -> Bool = { NSWorkspace.shared.open($0) }
    var locate: @MainActor () async throws -> Desktop = { try await Desktop.locate(remote: true) }
    var makeBridge: (URL) -> RemoteBridge = { Bridge(home: $0) }
    var home = FileManager.default.homeDirectoryForCurrentUser
    var probe: @MainActor (Site, Features) async -> Features = { await $0.supported($1) }
    var launch: @MainActor (Bool, String?, () -> Bool) async throws -> Void = { shared, address, ready in
        let desktop = try await Desktop.locate(remote: shared)
        try await desktop.restart(address: address, ready: ready)
    }
    private var bridge: RemoteBridge?
    private var refreshBridge = false
    private let store: DeviceStore
    private var lookup: Task<Void, Never>?
    var configured: Bool { provider?.key != nil }
    var needsRestart: Bool { pending || (session != nil && session?.connected != true) }
    var canRestart: Bool { !busy && (session == nil || session?.canLaunch == true) }
    var canEdit: Bool { !busy && (session == nil || session?.device != nil) }

    init(store: DeviceStore = .current) { self.store = store }

    func load(automatic: Bool) {
        do { binding = try store.load() }
        catch { report(error) }
        if automatic && (binding?.login != true || !store.registered()) { close(); return }
        do { provider = try config().provider() }
        catch { report(error) }
        origin = binding?.device.site ?? provider?.site.origin ?? ""
        endpoint = provider?.site.endpoint ?? binding.map { $0.device.site + "/codex/v1" } ?? ""
        fast = provider?.fast == true
        page = configured || binding != nil ? .settings : .local
        if automatic {
            connect(automatic: true)
        } else if let provider, configured, !provider.missing.isEmpty {
            lookup = Task {
                let features = await probe(provider.site, provider.missing)
                if !Task.isCancelled && !features.isEmpty && page == .settings && session == nil && !busy {
                    offered = features
                    page = .update
                }
            }
        }
    }

    func suggest(_ url: URL) {
        guard let site = Site.suggestion(url), provider == nil, binding == nil, session == nil, !busy,
              key.isEmpty, endpoint.isEmpty, origin.isEmpty else { return }
        endpoint = site.endpoint
        origin = site.origin
    }

    func edit() {
        lookup?.cancel()
        error = ""
        if let provider { endpoint = provider.site.endpoint }
        fast = provider?.fast == true
        page = .local
    }

    func settings() {
        lookup?.cancel()
        key = ""
        reveal = false
        error = ""
        if binding == nil, session == nil, let site = try? Site(endpoint) { origin = site.origin }
        page = .settings
    }

    func save() {
        guard !busy else { return }
        let update = page == .update
        let value = key.trimmingCharacters(in: .whitespacesAndNewlines)
        if !update && configured && value.isEmpty && fast == (provider?.fast == true) {
            settings()
            return
        }
        guard value.isPhaseKey || (value.isEmpty && configured) else {
            error = "请粘贴完整的 Phase 个人密钥。"
            return
        }
        guard let site = try? Site(endpoint) else { error = "请粘贴 Phase 的 HTTPS 接口地址。"; return }
        busy = true
        reveal = false
        error = ""
        Task {
            defer { busy = false }
            do {
                let config = try self.config()
                var features: Features = update ? offered : []
                if !configured { features = await probe(site, .all) }
                try config.save(site: site, key: value, fast: fast, adding: features, expected: provider)
                provider = try config.provider()
                endpoint = site.endpoint
                pending = true
                refreshBridge = bridge != nil
                settings()
            } catch { report(error) }
        }
    }

    func openSite(history: Bool = false) {
        do {
            let site = try Site(history ? origin : endpoint)
            guard browse(site.page(history: history)) else { throw Problem("请在浏览器中打开 Phase。") }
        } catch { report(error) }
    }

    func setLogin(_ enabled: Bool) {
        guard !busy, let device = binding?.device, !enabled || session?.device == device else { return }
        lookup?.cancel()
        do {
            try store.setLogin(enabled, for: device)
            binding?.login = enabled
            error = ""
        } catch {
            // Disabling is persisted before removing the login item, even if that removal fails.
            if let persisted = try? store.load() { binding = persisted }
            report(error)
        }
    }

    func connect(automatic: Bool = false) {
        guard !busy, bridge == nil else { return }
        lookup?.cancel()
        busy = true
        error = ""
        Task {
            defer { busy = false }
            do { try await start(allowAuthorization: !automatic) }
            catch { report(error); show() }
        }
    }

    private func start(allowAuthorization: Bool) async throws {
        _ = try config()
        let site = try Site(origin)
        let desktop = try await locate()
        var saved = try store.load()
        guard saved == binding else { throw Problem("本机授权已变化，请重新打开助手。") }
        let fm = FileManager.default
        func directory(_ path: String) -> Bool {
            var folder: ObjCBool = false
            return fm.fileExists(atPath: path, isDirectory: &folder) && folder.boolValue &&
                URL(fileURLWithPath: path).resolvingSymlinksInPath().path == path
        }
        if let old = saved, old.device.site != site.origin || !directory(old.device.cwd) {
            guard allowAuthorization, confirm("重新授权这台电脑？",
                "站点已变化或原目录不可用。确认后新绑定将替换原绑定，原设备可在网页撤销。", "重新授权")
            else { throw Problem("未更换设备授权。") }
            if old.login {
                try store.setLogin(false, for: old.device)
                binding?.login = false
            }
            saved = nil
        }
        guard allowAuthorization || saved != nil else { throw Problem("请先手动授权电脑。") }
        let folder = home.appendingPathComponent("Desktop").resolvingSymlinksInPath().path
        let cwd = saved?.device.cwd ?? (directory(folder) ? folder : home.resolvingSymlinksInPath().path)
        let link = try Connection(site: site, cwd: cwd, device: saved?.device)
        let child = makeBridge(home)
        origin = site.origin
        try child.start(link, desktop: desktop) { [weak self] in self?.receive($0, $1) }
        bridge = child
        session = link
    }

    private func receive(_ source: RemoteBridge, _ message: Connection.Message?) {
        guard source === bridge, var link = session else { return }
        do {
            guard let message else { throw Problem("连接已结束，请核对站点和 ChatGPT 版本。") }
            let action = try link.receive(message)
            session = link
            switch action {
            case .authorize(let url):
                guard browse(url) else { throw Problem("无法打开浏览器。请重新开启远程连接。") }
            case .confirm(let approval):
                show()
                let allowed = confirm("允许远程连接这台 Mac？", approval.prompt(site: link.site), "允许连接")
                guard source === bridge else { return }
                if !allowed {
                    try source.send(["confirm": false])
                    throw Problem("已取消授权。")
                }
                try link.approve(approval)
                session = link
                try source.send(["confirm": true])
            case .store(let device):
                try store.save(device)
                binding = DeviceBinding(device: device)
                try source.send(["saved": true])
            case .revoked:
                binding = nil
                try store.forget()
                throw Problem("设备授权已撤销。请重新授权后再连接。")
            case .status: break
            }
        } catch {
            disconnect()
            report(error)
            show()
        }
    }

    private func disconnect() {
        refreshBridge = false
        bridge?.stop()
        bridge = nil
        session = nil
    }

    @discardableResult
    func stop(quitting: Bool = false) -> Bool {
        guard !busy else { return false }
        guard bridge != nil else { return true }
        let action = quitting ? "退出助手" : "关闭远程"
        let login = quitting ? "保留登录时自动连接的选择。" : "同时取消登录时自动连接。"
        guard confirm(action + "？", login + "助手独立启动的任务可能中断，已连接的桌面可以继续使用。", action)
        else { return false }
        error = ""
        disconnect()
        if !quitting && binding?.login == true { setLogin(false) }
        return true
    }

    // This is the sole launch path. Rebuild the bridge only on explicit restart after a local change.
    func restart() {
        guard needsRestart, canRestart else { return }
        let original = bridge
        busy = true
        error = ""
        Task {
            defer { busy = false }
            do {
                guard original === bridge, session == nil || session?.canLaunch == true else { return }
                let shared = original != nil
                if shared && refreshBridge {
                    disconnect()
                    try await start(allowAuthorization: false)
                    try await waitForLink { self.session?.canLaunch == true }
                }
                let target = bridge
                let address = session?.address
                let count = session?.connections ?? 0
                try await launch(shared, address) {
                    !shared || (target === self.bridge && target?.running == true && self.session?.canLaunch == true &&
                                self.session?.address == address && address != nil)
                }
                if shared {
                    try await waitForLink {
                        self.session?.connected == true && (self.session?.connections ?? 0) > count
                    }
                }
                pending = false
                busy = false
                close()
            } catch { report(error) }
        }
    }

    private func waitForLink(_ ready: () -> Bool) async throws {
        for _ in 0..<200 {
            guard bridge?.running == true else { break }
            if ready() { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw Problem("未能确认桌面接入，请核对站点、设备授权和 ChatGPT 版本。")
    }

    private func report(_ failure: Error) {
        error = (failure as? Problem)?.message ?? "操作未完成，请检查本机权限和 ChatGPT 版本。"
    }
}
