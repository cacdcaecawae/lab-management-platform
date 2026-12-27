import Foundation
import Darwin

struct Problem: LocalizedError {
    let message: String
    init(_ text: String) { message = text }
    var errorDescription: String? { message }
}

extension String {
    func matches(_ expression: String) -> Bool {
        range(of: #"\A(?:"# + expression + #")\z"#, options: .regularExpression) != nil
    }
    var isPhaseKey: Bool { matches("[A-Za-z0-9_-]{43}") }
}

struct Site: Equatable {
    let origin: String
    var endpoint: String { origin + "/codex/v1" }

    init(_ input: String) throws {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let invalid = Problem("请粘贴 Phase「本地 Codex」中的 HTTPS 接口地址。")
        guard text.matches(#"https://(?:[A-Za-z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?(?:/codex/v1)?/?"#),
              let parts = URLComponents(string: text), let host = parts.host?.lowercased(),
              (1...65535).contains(parts.port ?? 443), host.count <= 253 else { throw invalid }
        let authority: String
        if host.contains(":") {
            var ip = in6_addr()
            var buffer = [CChar](repeating: 0, count: Int(INET6_ADDRSTRLEN))
            let literal = host.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
            guard inet_pton(AF_INET6, literal, &ip) == 1,
                  inet_ntop(AF_INET6, &ip, &buffer, socklen_t(INET6_ADDRSTRLEN)) != nil else { throw invalid }
            authority = "[" + String(cString: buffer) + "]"
        } else {
            guard host.components(separatedBy: ".").allSatisfy({
                $0.matches("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
            }) else { throw invalid }
            if host.matches("[0-9.]+") {
                var address = in_addr()
                guard inet_pton(AF_INET, host, &address) == 1 else { throw invalid }
            }
            authority = host
        }
        origin = "https://" + authority + (parts.port.flatMap { $0 == 443 ? nil : ":\($0)" } ?? "")
    }

    // Web links can suggest a public site, never authorize, provide a token or perform an action.
    static func suggestion(_ url: URL) -> Site? {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.scheme == "phasecodex", parts.host == "setup", parts.path.isEmpty,
              parts.user == nil, parts.password == nil, parts.port == nil, parts.fragment == nil,
              let items = parts.queryItems, items.count == 1, items[0].name == "site",
              let value = items[0].value, let site = try? Site(value), site.origin == value else { return nil }
        return site
    }

    func page(history: Bool = false) -> URL {
        URL(string: origin + (history ? "/codex#history" : "/codex"))!
    }
}

struct Features: OptionSet {
    let rawValue: Int
    static let socket = Features(rawValue: 1)
    static let tools = Features(rawValue: 2)
    static let all: Features = [.socket, .tools]
}

// Probe only the public routes, just like the Windows client. Never send credentials or follow redirects.
private final class Probe: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    static func supports(_ site: Site, feature: Features) async -> Bool {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.timeoutIntervalForResource = 4
        let session = URLSession(configuration: config, delegate: Probe(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let socket = feature == .socket
        var request = URLRequest(url: URL(string: site.endpoint + (socket ? "/responses" : "/alpha/search"))!)
        if socket { request.setValue("responses-v1", forHTTPHeaderField: "X-Phase-Probe") }
        else { request.httpMethod = "POST" }
        guard let (_, response) = try? await session.bytes(for: request),
              let http = response as? HTTPURLResponse else { return false }
        return socket ? http.statusCode == 204 && http.value(forHTTPHeaderField: "X-Phase-Transport") == "responses-v1"
                      : http.statusCode == 401
    }
}

extension Site {
    func supported(_ wanted: Features) async -> Features {
        var result: Features = []
        for feature in [Features.socket, .tools] where wanted.contains(feature) {
            if Task.isCancelled { return [] }
            if await Probe.supports(self, feature: feature) { result.insert(feature) }
        }
        return result
    }
}
