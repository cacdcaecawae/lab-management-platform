import Foundation
import TOMLDecoder

private let conflict = Problem("已有 Phase 设置不同，请核对 .codex/config.toml。没有覆盖原配置。")
private let marker = "x-openai-actor-authorization"
private let markerValue = "local-image-extension"
private let search = "supports_standalone_web_search"

private func parse(_ text: String) throws -> TOMLTable {
    do {
        let root = try TOMLTable(source: text)
        // Some values are parsed lazily. Validate the entire document before any edit.
        let _: [String: Any] = try Dictionary(root)
        return root
    } catch {
        throw Problem("无法解析 Codex 配置。请先检查 TOML 格式。")
    }
}

struct Provider: Equatable {
    let site: Site
    let key: String?
    let fast: Bool?
    let socket: Bool?
    let webSearch: Bool?
    let marked: Bool
    var missing: Features {
        var result: Features = []
        if socket == nil { result.insert(.socket) }
        if webSearch == nil || !marked { result.insert(.tools) }
        return result
    }

    static func read(_ document: String) throws -> Provider? {
        let root = try parse(document.withoutBOM)
        guard root.contains(key: "model_providers") else { return nil }
        guard let providers = try? root.table(forKey: "model_providers") else { throw conflict }
        guard providers.contains(key: "phase") else { return nil }
        let fields = ["name", "base_url", "wire_api", "experimental_bearer_token", "env_key",
                      "requires_openai_auth", "supports_websockets", "http_headers", search]
        guard let phase = try? providers.table(forKey: "phase"),
              phase.keys.allSatisfy(fields.contains),
              (try? phase.string(forKey: "name")) == "Phase",
              (try? phase.string(forKey: "wire_api")) == "responses",
              let url = try? phase.string(forKey: "base_url"),
              let site = try? Site(url), site.endpoint == url else { throw conflict }
        let key = try? phase.string(forKey: "experimental_bearer_token")
        // The old manual env_key setup may be migrated only with a newly supplied key.
        if phase.contains(key: "env_key") {
            guard !phase.contains(key: "experimental_bearer_token"),
                  (try? phase.string(forKey: "env_key")) == "PHASE_CODEX_KEY" else { throw conflict }
        } else if key?.isPhaseKey != true { throw conflict }
        func flag(_ name: String) throws -> Bool? {
            guard phase.contains(key: name) else { return nil }
            guard let value = try? phase.bool(forKey: name) else { throw conflict }
            return value
        }
        let marked = phase.contains(key: "http_headers")
        if marked {
            guard let headers = try? phase.table(forKey: "http_headers"), headers.keys == [marker],
                  (try? headers.string(forKey: marker)) == markerValue else { throw conflict }
        }
        return try Provider(site: site, key: key, fast: flag("requires_openai_auth"),
                            socket: flag("supports_websockets"), webSearch: flag(search), marked: marked)
    }

    static func checkOther(_ text: String, policy: Bool) throws {
        let root = try parse(text.withoutBOM)
        if policy && root.contains(key: "model_provider") && (try? root.string(forKey: "model_provider")) != "phase" {
            throw Problem("系统策略指定了其他提供商，请联系管理员核对。")
        }
        if root.contains(key: "model_providers") {
            guard let providers = try? root.table(forKey: "model_providers"),
                  !providers.contains(key: "phase") else { throw conflict }
        }
    }

    static func edit(_ document: String, site: Site, key input: String, fast: Bool,
                     adding features: Features) throws -> String {
        let old = try read(document)
        guard old == nil || old?.site == site else { throw conflict }
        let supplied = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let key = supplied.isEmpty ? old?.key : supplied
        guard let key, key.isPhaseKey else { throw Problem("请粘贴完整的 Phase 个人密钥。") }
        var text = document.withoutBOM
        let root = try parse(text)
        let eol = text.contains("\r\n") ? "\r\n" : "\n"
        let expected = Provider(site: site, key: key, fast: fast || old?.fast != nil ? fast : nil,
                                socket: old?.socket ?? (features.contains(.socket) ? true : nil),
                                webSearch: old?.webSearch ?? (features.contains(.tools) ? true : nil),
                                marked: old?.marked == true || features.contains(.tools))
        // Only a new key changes the default. Preserve every unrelated byte, including inline comments.
        if !supplied.isEmpty {
            let value = #"model_provider = "phase""#
            if !root.contains(key: "model_provider") {
                text = value + eol + text
            } else if (try? root.string(forKey: "model_provider")) != "phase" {
                let firstTable = try nextTable(in: text, from: text.startIndex)
                let range = text.startIndex..<firstTable
                try replaceOne(#"model_provider[ \t]*=[ \t]*(?:"[^"\r\n]*"|'[^'\r\n]*')"#, with: value, in: &text, range: range)
            }
        }

        if old == nil {
            if !text.isEmpty && !text.hasSuffix(eol) { text += eol }
            text += ["[model_providers.phase]", #"name = "Phase""#, "base_url = \"\(site.endpoint)\"",
                     #"wire_api = "responses""#, "experimental_bearer_token = \"\(key)\"", ""].joined(separator: eol)
        } else if old?.key != key {
            let field = old?.key == nil ? "env_key" : "experimental_bearer_token"
            let section = try body(text)
            try replaceOne(field + #"[ \t]*=[ \t]*(?:"[A-Za-z0-9_-]*"|'[A-Za-z0-9_-]*')"#,
                           with: "experimental_bearer_token = \"\(key)\"", in: &text, range: section)
        }
        var add = [String]()
        if old?.fast != expected.fast {
            if old?.fast == nil { add.append("requires_openai_auth = true") }
            else {
                let section = try body(text)
                try replaceOne(#"requires_openai_auth[ \t]*=[ \t]*(?:true|false)"#,
                               with: "requires_openai_auth = \(fast)", in: &text, range: section)
            }
        }
        if old?.socket != expected.socket { add.append("supports_websockets = true") }
        if old?.marked != true && expected.marked {
            add.append("http_headers = { \"\(marker)\" = \"\(markerValue)\" }")
        }
        if old?.webSearch != expected.webSearch { add.append("\(search) = true") }
        if !add.isEmpty {
            let start = try body(text).lowerBound
            text.insert(contentsOf: add.joined(separator: eol) + eol, at: start)
        }
        let after = try parse(text)
        guard try read(text) == expected,
              supplied.isEmpty || (try? after.string(forKey: "model_provider")) == "phase" else { throw conflict }
        return (document.hasPrefix("\u{feff}") ? "\u{feff}" : "") + text
    }

    // Use the same UTF-16 regex engine for all line boundaries. CRLF is one Swift Character.
    private static func nextTable(in text: String, from start: String.Index) throws -> String.Index {
        let re = try NSRegularExpression(pattern: #"(?m)^[ \t]*\["#)
        let range = NSRange(start..<text.endIndex, in: text)
        guard let match = re.firstMatch(in: text, range: range) else { return text.endIndex }
        guard let section = Range(match.range, in: text) else { throw conflict }
        return section.lowerBound
    }

    // Accept only a conventional section and a single unambiguous assignment.
    private static func body(_ text: String) throws -> Range<String.Index> {
        let header = try NSRegularExpression(pattern: #"(?m)^[ \t]*\[model_providers\.phase\][ \t]*(?:#[^\r\n]*)?\r?\n"#)
        let matches = header.matches(in: text, range: NSRange(text.startIndex..<text.endIndex, in: text))
        guard matches.count == 1, let match = Range(matches[0].range, in: text) else { throw conflict }
        let end = try nextTable(in: text, from: match.upperBound)
        return match.upperBound..<end
    }

    private static func replaceOne(_ pattern: String, with value: String, in text: inout String,
                                   range: Range<String.Index>) throws {
        let re = try NSRegularExpression(pattern: #"(?m)^[ \t]*("# + pattern + #")(?=[ \t]*(?:#[^\r\n]*)?\r?$)"#)
        let matches = re.matches(in: text, range: NSRange(range, in: text))
        guard matches.count == 1, let match = Range(matches[0].range(at: 1), in: text) else { throw conflict }
        text.replaceSubrange(match, with: value)
    }
}

private extension String {
    var withoutBOM: String { hasPrefix("\u{feff}") ? String(dropFirst()) : self }
}
