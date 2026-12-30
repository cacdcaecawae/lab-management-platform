import XCTest
@testable import PhaseCodex

private let demo = String(repeating: "D", count: 43)
private let replacement = String(repeating: "r", count: 43)

final class ProviderTests: XCTestCase {
    private let site = try! Site("https://phase.invalid:8443")

    func testOnlyPublicHTTPSOriginCanBeSuggested() throws {
        XCTAssertEqual(try Site(" https://PHASE.invalid:443/codex/v1/ ").origin, "https://phase.invalid")
        XCTAssertEqual(try Site("https://[::1]:8443").origin, "https://[::1]:8443")
        for text in ["http://phase.invalid", "https://login@phase.invalid", "https://phase.invalid:0",
                     "https://phase.invalid:99999", "https://phase.invalid/a", "https://phase.invalid?key=1",
                     "https://bad\nhost", "https://phase.invalid/#history", "https://bad..name"] {
            XCTAssertThrowsError(try Site(text))
        }
        let good = "phasecodex://setup?site=https%3A%2F%2Fphase.invalid%3A8443"
        XCTAssertEqual(Site.suggestion(URL(string: good)!), site)
        for bad in [good + "&key=x", good + "&site=bad", good + "#autorun", good + "%2Fcodex%2Fv1",
                    good.replacingOccurrences(of: "setup", with: "restart")] {
            XCTAssertNil(Site.suggestion(URL(string: bad)!))
        }
    }

    func testFirstSaveAndRotationPreserveUnrelatedBytesAndComments() throws {
        let before = "\u{feff}model_provider = 'openai'   # old\r\nmodel = 'personal'\r\n[mcp_servers.lab]\r\nurl = 'https://mcp.invalid'"
        let first = try Provider.edit(before, site: site, key: demo, fast: false, adding: .all)
        XCTAssertTrue(first.hasPrefix(before.replacingOccurrences(of: "'openai'", with: "\"phase\"")))
        let provider = try XCTUnwrap(Provider.read(first))
        XCTAssertEqual(provider.site, site)
        XCTAssertNil(provider.fast)
        XCTAssertEqual(provider.missing, [])
        XCTAssertEqual(try Provider.edit(first, site: site, key: demo, fast: false, adding: .all), first)
        let next = try Provider.edit(first, site: site, key: replacement, fast: false, adding: [])
        XCTAssertEqual(next, first.replacingOccurrences(of: demo, with: replacement))
    }

    func testCRLFConfigOnDiskKeepsBOMCommentsAndNextTableDuringRotation() throws {
        let store = try temporaryConfig()
        let original = [
            "\u{feff}model_provider = 'phase' # 当前选择",
            "[model_providers.phase] # 保留这一行",
            "name = 'Phase'", "wire_api = 'responses'", "base_url = '\(site.endpoint)'",
            "experimental_bearer_token = \"\(demo)\"   # old",
            "requires_openai_auth = false", "[other]", "requires_openai_auth = false",
            "experimental_bearer_token = 'not-phase'",
        ].joined(separator: "\r\n")
        try Data(original.utf8).write(to: store.config)
        let previous = try XCTUnwrap(store.provider())
        try store.save(site: site, key: replacement, fast: true, adding: [], expected: previous)
        let expected = original.replacingOccurrences(of: demo, with: replacement)
            .replacingOccurrences(of: "false\r\n[other]", with: "true\r\n[other]")
        XCTAssertEqual(try Data(contentsOf: store.config), Data(expected.utf8))
    }

    func testFastAndOptionalUpdatesDoNotSwitchAccounts() throws {
        var initial = try Provider.edit("", site: site, key: demo, fast: false, adding: [])
        initial = initial.replacingOccurrences(of: #"model_provider = "phase""#, with: #"model_provider = "openai""#)
        initial += "supports_websockets = false\nsupports_standalone_web_search = false\n"
        let edited = try Provider.edit(initial, site: site, key: "", fast: true, adding: .all)
        let provider = try XCTUnwrap(Provider.read(edited))
        XCTAssertEqual(provider.fast, true)
        XCTAssertEqual(provider.socket, false)
        XCTAssertEqual(provider.webSearch, false)
        XCTAssertTrue(provider.marked)
        XCTAssertTrue(edited.hasPrefix(#"model_provider = "openai""#))
        XCTAssertEqual(provider.key, demo)
        let off = try Provider.edit(edited, site: site, key: "", fast: false, adding: [])
        XCTAssertEqual(try Provider.read(off)?.fast, false)
        XCTAssertTrue(off.hasPrefix(#"model_provider = "openai""#))
    }

    func testAcceptsPreviousMacScriptAndRequiresFreshKeyToMigrateEnv() throws {
        let original = """
        model_provider = "phase"
        [model_providers.phase]
        name = "Phase"
        base_url = "\(site.endpoint)"
        wire_api = "responses"
        experimental_bearer_token = "\(demo)"
        http_headers = { "x-openai-actor-authorization" = "local-image-extension" }
        supports_standalone_web_search = true
        """
        XCTAssertEqual(try Provider.read(original)?.missing, .socket)
        let old = original.replacingOccurrences(of: "experimental_bearer_token = \"\(demo)\"", with: "env_key = \"PHASE_CODEX_KEY\"")
        XCTAssertNil(try Provider.read(old)?.key)
        XCTAssertThrowsError(try Provider.edit(old, site: site, key: "", fast: true, adding: []))
        XCTAssertEqual(try Provider.edit(old, site: site, key: demo, fast: false, adding: []), original)
    }

    func testRejectsConflictsAndNeverChangesAKeyInAMultilineString() throws {
        let valid = try Provider.edit("", site: site, key: demo, fast: false, adding: [])
        for bad in [valid + "api_key = 'unknown'", valid + "http_headers = { secret = 'private' }",
                    valid + "supports_websockets = 'false'", valid + "[model_providers.phase]\n",
                    valid.replacingOccurrences(of: "phase.invalid", with: "other.invalid"),
                    "description = '''\n[model_providers.phase]\n'''\n" + valid,
                    "model_providers.phase.name = 'Phase'\n", "bad = ["] {
            XCTAssertThrowsError(try Provider.edit(bad, site: site, key: replacement, fast: true, adding: .all))
        }
        XCTAssertThrowsError(try Provider.checkOther("model_provider = 'other'", policy: true))
        XCTAssertThrowsError(try Provider.checkOther(valid, policy: false))
        XCTAssertThrowsError(try Provider.edit("", site: site, key: "short", fast: false, adding: []))
    }

    func testPrivateAtomicSaveAndStaleWriter() throws {
        let store = try temporaryConfig()
        try store.save(site: site, key: demo, fast: false, adding: [], expected: nil)
        let initial = try Data(contentsOf: store.config)
        let previous = try store.provider()
        try store.save(site: site, key: replacement, fast: true, adding: .all, expected: previous)
        XCTAssertThrowsError(try store.save(site: site, key: demo, fast: false, adding: [], expected: previous))
        XCTAssertEqual(try store.provider()?.key, replacement)
        let files = try FileManager.default.contentsOfDirectory(at: store.folder, includingPropertiesForKeys: nil)
        XCTAssertEqual(files.count, 2)
        let backup = try XCTUnwrap(files.first { $0.lastPathComponent.hasSuffix(".phase.bak") })
        XCTAssertEqual(try Data(contentsOf: backup), initial)
        for file in files {
            let attributes = try FileManager.default.attributesOfItem(atPath: file.path)
            XCTAssertEqual(attributes[.posixPermissions] as? Int, 0o600)
        }
    }

    func testInvalidUTF8IsNeverSilentlyReplaced() throws {
        let store = try temporaryConfig()
        let bytes = Data([0x23, 0x20, 0xff, 0x0a])
        try bytes.write(to: store.config)
        XCTAssertThrowsError(try store.provider())
        XCTAssertThrowsError(try store.save(site: site, key: demo, fast: false, adding: [], expected: nil))
        XCTAssertEqual(try Data(contentsOf: store.config), bytes)
    }

    func testRefusesLinkedOrConflictingConfig() throws {
        let store = try temporaryConfig()
        let file = store.folder.appendingPathComponent("other.config.toml")
        try Data("[model_providers.phase]\n".utf8).write(to: file)
        XCTAssertThrowsError(try store.save(site: site, key: demo, fast: false, adding: [], expected: nil))
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.config.path))
        try FileManager.default.createSymbolicLink(at: store.config, withDestinationURL: file)
        XCTAssertThrowsError(try store.provider())
        XCTAssertEqual(try String(contentsOf: file, encoding: .utf8), "[model_providers.phase]\n")
    }
}

extension XCTestCase {
    func temporaryConfig() throws -> ConfigStore {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("隔离 Mac \(UUID().uuidString)")
        try fm.createDirectory(at: root, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        addTeardownBlock { try? fm.removeItem(at: root) }
        return ConfigStore(folder: root, system: root.appendingPathComponent("etc"))
    }
}
