import XCTest
@testable import PhaseCodex

private let site = try! Site("https://phase.invalid")
private let folder = "/Users/test/测试目录"
private let sample = String(repeating: "a", count: 43)
private let endpoint = "ws://127.0.0.1:34567/" + sample
private let challenge = site.origin + "/codex#authorize=" + String(repeating: "f", count: 64)

private func device(_ account: String = "学生甲", history: Bool = true) -> Device {
    Device(site: site.origin, cwd: folder, id: UUID().uuidString.lowercased(), token: sample, key: sample,
           member: account, label: "测试电脑", history: history, permissionChanges: true, threadFiles: true)
}

final class ConnectionTests: XCTestCase {
    func testAuthorizationNeedsBrowserThenLocalConfirmationAndSameIdentity() throws {
        let saved = device()
        var link = try Connection(site: site, cwd: folder, device: nil)
        let bound = Connection.Message(type: "bound", device: saved)
        XCTAssertThrowsError(try link.receive(bound))
        XCTAssertThrowsError(try link.receive(.init(type: "authorize", url: challenge + "&other=1")))
        XCTAssertThrowsError(try link.receive(.init(type: "authorize", url: challenge.replacingOccurrences(of: "phase.", with: "other."))))
        XCTAssertEqual(try link.receive(.init(type: "authorize", url: challenge)), .authorize(URL(string: challenge)!))
        XCTAssertThrowsError(try link.receive(.init(type: "confirm", member: "甲\n乙", label: saved.label, cwd: folder)))
        XCTAssertThrowsError(try link.receive(.init(type: "confirm", member: saved.member, label: saved.label, cwd: "/other")))
        let prompt = Approval(cwd: folder, member: saved.member, label: saved.label)
        XCTAssertThrowsError(try link.approve(prompt))
        XCTAssertEqual(try link.receive(.init(type: "confirm", member: saved.member, label: saved.label, cwd: folder)), .confirm(prompt))
        XCTAssertThrowsError(try link.approve(Approval(cwd: folder, member: "其他账号", label: saved.label)))
        XCTAssertThrowsError(try link.receive(bound))
        try link.approve(prompt)
        XCTAssertThrowsError(try link.receive(.init(type: "bound", device: device("学生乙"))))
        XCTAssertThrowsError(try link.receive(.init(type: "bound", device: device(history: false))))
        XCTAssertEqual(try link.receive(bound), .store(saved))
        XCTAssertThrowsError(try link.receive(bound))
        XCTAssertFalse(link.canLaunch)
    }

    func testResumeNeverChangesSiteDirectoryOrScope() throws {
        let saved = device()
        XCTAssertThrowsError(try Connection(site: Site("https://elsewhere.invalid"), cwd: folder, device: saved))
        XCTAssertThrowsError(try Connection(site: site, cwd: "/another", device: saved))
        XCTAssertThrowsError(try Connection(site: site, cwd: folder, device: device(history: false)))
        var link = try Connection(site: site, cwd: folder, device: saved)
        XCTAssertThrowsError(try link.receive(.init(type: "authorize", url: challenge)))
        XCTAssertThrowsError(try link.receive(.init(type: "status", state: "online")))
        XCTAssertThrowsError(try link.receive(.init(type: "desktop", state: "connected")))
    }

    func testSiteOnlineIsNotDesktopConnected() throws {
        var link = try Connection(site: site, cwd: folder, device: device())
        for invalid in ["ws://localhost:4321/", "ws://127.0.0.1:80/", "ws://127.0.0.1:65536/", "ws://192.0.2.1:8000/"] {
            XCTAssertThrowsError(try link.receive(.init(type: "desktop", state: "ready", url: invalid + sample)))
        }
        XCTAssertFalse(Connection.localAddress(endpoint + "?redirect=1"))
        _ = try link.receive(.init(type: "desktop", state: "ready", url: endpoint))
        XCTAssertFalse(link.canLaunch)
        _ = try link.receive(.init(type: "status", state: "online"))
        XCTAssertTrue(link.canLaunch)
        XCTAssertFalse(link.connected)
        _ = try link.receive(.init(type: "desktop", state: "connected"))
        XCTAssertEqual(link.connections, 1)
        _ = try link.receive(.init(type: "status", state: "offline"))
        XCTAssertTrue(link.connected)
        XCTAssertFalse(link.canLaunch)
        _ = try link.receive(.init(type: "status", state: "online"))
        _ = try link.receive(.init(type: "desktop", state: "disconnected"))
        _ = try link.receive(.init(type: "desktop", state: "connected"))
        XCTAssertEqual(link.connections, 2)
        XCTAssertEqual(try link.receive(.init(type: "status", state: "revoked")), .revoked)
        XCTAssertNil(link.device)
        XCTAssertNil(link.address)
        XCTAssertFalse(link.canLaunch)
    }

    func testDeviceStoreRequiresBindingAndRollsBackFailedOptIn() throws {
        let saved = device()
        var record: DeviceBinding?
        var login = false, reject = false
        let store = DeviceStore(load: { record }, write: {
            if reject { throw Problem("模拟保存失败") }
            record = $0
        }, register: { login = $0 }, registered: { login })
        XCTAssertThrowsError(try store.setLogin(true, for: saved))
        XCTAssertThrowsError(try store.save(device(history: false)))
        try store.save(saved)
        XCTAssertEqual(record?.login, false)
        reject = true
        XCTAssertThrowsError(try store.setLogin(true, for: saved))
        XCTAssertFalse(login)
        reject = false
        try store.setLogin(true, for: saved)
        XCTAssertTrue(login)
        try store.setLogin(false, for: saved)
        XCTAssertFalse(login)
        XCTAssertEqual(record?.device, saved)
        try store.forget()
        XCTAssertNil(record)
    }

    func testBridgeDropsOverridesButKeepsWhatDesktopTasksUse() {
        let overrides = ["NODE_OPTIONS", "NODE_PATH", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_USE_ENV_PROXY", "CODEX_HOME",
                         "CODEX_APP_SERVER_WS_URL"]
        let kept = ["SSH_AUTH_SOCK", "HTTPS_PROXY", "OPENAI_API_KEY", "PATH"]
        let environment = Bridge.environment(home: URL(fileURLWithPath: folder),
            source: Dictionary(uniqueKeysWithValues: (overrides + kept).map { ($0, sample) }))
        for name in overrides { XCTAssertNil(environment[name]) }
        for name in kept { XCTAssertEqual(environment[name], sample) }
        XCTAssertEqual(environment["HOME"], folder)
    }
}
