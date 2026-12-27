import Foundation

struct Device: Codable, Equatable {
    let site, cwd, id, token, key, member, label: String
    let history, permissionChanges, threadFiles: Bool

    var valid: Bool {
        history && permissionChanges && threadFiles && UUID(uuidString: id)?.uuidString.lowercased() == id &&
        token.isPhaseKey && key.isPhaseKey && (try? Site(site))?.origin == site &&
        Approval(cwd: cwd, member: member, label: label).valid
    }
}

struct Approval: Equatable {
    let cwd, member, label: String
    var valid: Bool {
        cwd.hasPrefix("/") && cwd.utf8.count <= 2048 && member.utf16.count <= 606 && label.utf16.count <= 64 &&
        [cwd, member, label].allSatisfy {
            !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
            $0.range(of: #"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]"#, options: .regularExpression) == nil
        }
    }

    func prompt(site: Site) -> String {
        """
        站点　\(site.origin)
        账号　\(member)
        设备　\(label)
        默认目录　\(cwd)

        该账号可以查看和继续本机当前用户的全部 Codex 对话，包括个人订阅的历史，还能新建任务和批准操作。已有任务沿用原权限，单次批准的命令也可能在沙箱外运行。
        该账号可预览和下载对话工作目录内 Codex 修改或在回答中链接的文档、图片和文本文件。也可调整每条对话的权限，包括完全访问，可能无需逐次批准即可执行命令、读写文件和访问网络。
        """
    }
}

// Only the installed helper and its private child pipe use this protocol. The browser never supplies a CLI or a URL.
struct Connection {
    struct Message: Decodable {
        let type: String
        var state, url, member, label, cwd: String?
        var device: Device?
    }

    enum Action: Equatable {
        case authorize(URL), confirm(Approval), store(Device), revoked, status
    }

    let site: Site
    let cwd: String
    private(set) var device: Device?
    private var requested = false
    private var offered: Approval?
    private var approved: Approval?
    private(set) var online = false
    private(set) var address: String?
    private(set) var connected = false
    private(set) var connections = 0
    private(set) var status = "正在连接…"
    var canLaunch: Bool { online && address != nil && device != nil }

    init(site: Site, cwd: String, device: Device?) throws {
        if let device {
            guard device.valid, device.site == site.origin, device.cwd == cwd else {
                throw Problem("授权与当前站点或目录不符，请重新授权。")
            }
        }
        self.site = site
        self.cwd = cwd
        self.device = device
    }

    mutating func approve(_ approval: Approval) throws {
        guard offered == approval, device == nil, approved == nil else {
            throw Problem("授权信息已变化。")
        }
        approved = approval
    }

    static func localAddress(_ address: String) -> Bool {
        guard address.matches(#"ws://127\.0\.0\.1:[1-9][0-9]{3,4}/[A-Za-z0-9_-]{43}"#),
              let port = URLComponents(string: address)?.port else { return false }
        return (1024...65535).contains(port)
    }

    mutating func receive(_ message: Message) throws -> Action {
        let invalid = Problem("连接信息有误，请检查站点和 ChatGPT 版本后重新连接。")
        switch message.type {
        case "authorize" where device == nil && !requested:
            let prefix = site.origin + "/codex#authorize="
            guard let value = message.url, value.hasPrefix(prefix),
                  String(value.dropFirst(prefix.count)).matches("[0-9a-f]{64}"), let url = URL(string: value) else { throw invalid }
            requested = true
            status = "请在浏览器授权，再回到这里核对账号和设备。"
            return .authorize(url)
        case "confirm" where requested && device == nil && offered == nil:
            guard let member = message.member, let label = message.label, message.cwd == cwd else { throw invalid }
            let approval = Approval(cwd: cwd, member: member, label: label)
            guard approval.valid else { throw invalid }
            offered = approval
            return .confirm(approval)
        case "bound" where device == nil:
            guard let saved = message.device, let approved, saved.valid, saved.site == site.origin,
                  saved.member == approved.member, saved.label == approved.label, saved.cwd == approved.cwd else { throw invalid }
            device = saved
            return .store(saved)
        case "desktop" where device != nil:
            switch message.state {
            case "ready":
                guard address == nil, let url = message.url, Self.localAddress(url) else { throw invalid }
                address = url
            case "connected", "disconnected":
                guard address != nil, message.url == nil else { throw invalid }
                if !connected && message.state == "connected" { connections += 1 }
                connected = message.state == "connected"
            default: throw Problem("本机服务未就绪，请检查 ChatGPT 版本后重试。")
            }
        case "status" where device != nil:
            online = false
            switch message.state {
            case "connecting": status = "正在连接…"
            case "offline": status = "网络已断开，正在重连…"
            case "revoked":
                device = nil
                address = nil
                connected = false
                return .revoked
            case "online" where address != nil:
                online = true
                status = "站点在线"
            default: throw invalid
            }
        default: throw invalid
        }
        return .status
    }
}
