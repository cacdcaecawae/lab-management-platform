import Carbon
import XCTest
@testable import PhaseCodex

private let site = try! Site("https://phase.invalid")
private let sample = String(repeating: "S", count: 43)
private let challenge = site.origin + "/codex#authorize=" + String(repeating: "1", count: 64)
private let address = "ws://127.0.0.1:34156/" + sample

private final class FakeBridge: RemoteBridge {
    var running = false
    var initial: Connection?
    var replies = [[String: Bool]]()
    var callback: (@MainActor (RemoteBridge, Connection.Message?) -> Void)?

    func start(_ session: Connection, desktop: Desktop,
               receive: @escaping @MainActor (RemoteBridge, Connection.Message?) -> Void) throws {
        initial = session
        running = true
        callback = receive
    }
    func send(_ reply: [String: Bool]) throws { replies.append(reply) }
    func stop() { running = false }
    @MainActor func emit(_ message: Connection.Message) { callback?(self, message) }
}

// No real app, website, login item, Keychain or user configuration participates in these tests.
@MainActor
private final class Fixture {
    let config: ConfigStore
    var saved: DeviceBinding?
    var login = false
    var urls: [URL] = []
    var prompts: [String] = []
    var allow = true
    var launches = 0
    var closes = 0
    var children = [FakeBridge]()
    var device: Device {
        Device(site: site.origin, cwd: config.folder.resolvingSymlinksInPath().path,
               id: "01234567-89ab-cdef-0123-456789abcdef", token: sample, key: sample,
               member: "成员", label: "隔离 Mac", history: true, permissionChanges: true, threadFiles: true)
    }

    init(_ config: ConfigStore) { self.config = config }

    func open(automatic: Bool = false) -> Assistant {
        let store = DeviceStore(load: { self.saved }, write: { self.saved = $0 },
                                register: { self.login = $0 }, registered: { self.login })
        let model = Assistant(store: store)
        model.config = { self.config }
        model.home = config.folder
        model.browse = { self.urls.append($0); return true }
        model.confirm = { _, detail, _ in self.prompts.append(detail); return self.allow }
        model.close = { self.closes += 1 }
        model.makeBridge = { home in
            XCTAssertEqual(home, self.config.folder)
            let child = FakeBridge()
            self.children.append(child)
            return child
        }
        model.locate = { Desktop(app: self.config.folder) }
        model.probe = { target, wanted in
            XCTAssertEqual(target, site)
            return wanted
        }
        model.launch = { shared, url, ready in
            XCTAssertTrue(ready())
            XCTAssertEqual(url, shared ? address : nil)
            self.launches += 1
            if shared { self.children.last?.emit(.init(type: "desktop", state: "connected")) }
        }
        model.load(automatic: automatic)
        return model
    }
}

final class AssistantTests: XCTestCase {
    @MainActor private func waitUntil(_ predicate: () -> Bool) async throws {
        for _ in 0..<100 {
            if predicate() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTFail("助手没有完成预期操作")
    }

    @MainActor func testFirstSaveAndRestartAreSeparateChoices() async throws {
        let fixture = Fixture(try temporaryConfig())
        let model = fixture.open()
        let hint = URL(string: "phasecodex://setup?site=https%3A%2F%2Fphase.invalid")!
        model.suggest(hint)
        model.suggest(URL(string: "phasecodex://setup?site=https%3A%2F%2Fother.invalid")!)
        XCTAssertEqual(model.endpoint, site.endpoint)
        XCTAssertTrue(fixture.urls.isEmpty)
        model.openSite()
        XCTAssertEqual(fixture.urls, [site.page()])
        model.key = "invalid"
        model.save()
        XCTAssertFalse(model.error.isEmpty)
        XCTAssertNil(try fixture.config.provider())
        model.key = sample
        model.reveal = true
        model.save()
        try await waitUntil { !model.busy }
        XCTAssertTrue(model.error.isEmpty)
        XCTAssertEqual(model.page, .settings)
        XCTAssertFalse(model.reveal)
        XCTAssertTrue(model.key.isEmpty)
        XCTAssertEqual(try fixture.config.provider()?.missing, [])
        XCTAssertTrue(model.pending)
        model.close()
        XCTAssertEqual(fixture.launches, 0)
        XCTAssertTrue(model.pending)
        model.restart()
        try await waitUntil { !model.busy }
        XCTAssertFalse(model.pending)
        XCTAssertEqual(fixture.launches, 1)
        XCTAssertEqual(fixture.closes, 2)
        let reopened = fixture.open()
        XCTAssertEqual(reopened.page, .settings)
        reopened.edit()
        XCTAssertTrue(reopened.key.isEmpty)
        reopened.save()
        XCTAssertFalse(reopened.pending)
        XCTAssertTrue(fixture.children.isEmpty)
    }

    @MainActor func testUpdateIsOptionalAndKeepsExistingKey() async throws {
        let fixture = Fixture(try temporaryConfig())
        try fixture.config.save(site: site, key: sample, fast: true, adding: [], expected: nil)
        let original = try Data(contentsOf: fixture.config.config)
        let first = fixture.open()
        try await waitUntil { first.page == .update }
        first.settings()
        XCTAssertEqual(try Data(contentsOf: fixture.config.config), original)
        let second = fixture.open()
        try await waitUntil { second.page == .update }
        second.save()
        try await waitUntil { !second.busy }
        let provider = try XCTUnwrap(fixture.config.provider())
        XCTAssertEqual(provider.missing, [])
        XCTAssertEqual(provider.fast, true)
        XCTAssertEqual(provider.key, sample)
        XCTAssertEqual(fixture.launches, 0)
    }

    @MainActor func testRemoteOnlyConsentRejectionThenApprovalDesktopAndRevocation() async throws {
        let fixture = Fixture(try temporaryConfig())
        let model = fixture.open()
        model.endpoint = site.endpoint
        model.settings()
        let device = fixture.device
        let ask = Connection.Message(type: "confirm", member: device.member, label: device.label, cwd: device.cwd)
        fixture.allow = false
        model.connect()
        try await waitUntil { !model.busy }
        let rejected = try XCTUnwrap(fixture.children.last)
        rejected.emit(.init(type: "authorize", url: challenge))
        rejected.emit(ask)
        XCTAssertEqual(fixture.urls.first?.absoluteString, challenge)
        XCTAssertTrue(fixture.prompts.first?.contains("完全访问") == true)
        XCTAssertEqual(rejected.replies, [["confirm": false]])
        XCTAssertFalse(rejected.running)
        XCTAssertNil(fixture.saved)
        fixture.allow = true
        model.connect()
        try await waitUntil { !model.busy }
        let child = try XCTUnwrap(fixture.children.last)
        rejected.emit(.init(type: "bound", device: device))
        XCTAssertNil(fixture.saved)
        child.emit(.init(type: "authorize", url: challenge))
        child.emit(ask)
        child.emit(.init(type: "bound", device: device))
        XCTAssertEqual(child.replies, [["confirm": true], ["saved": true]])
        XCTAssertEqual(fixture.saved?.login, false)
        child.emit(.init(type: "desktop", state: "ready", url: address))
        XCTAssertFalse(model.canRestart)
        child.emit(.init(type: "status", state: "online"))
        XCTAssertTrue(model.needsRestart)
        XCTAssertEqual(fixture.launches, 0)
        model.restart()
        try await waitUntil { !model.busy }
        XCTAssertTrue(model.session?.connected == true)
        XCTAssertEqual(fixture.launches, 1)
        model.setLogin(true)
        child.emit(.init(type: "status", state: "offline"))
        child.emit(.init(type: "status", state: "online"))
        XCTAssertEqual(fixture.launches, 1)
        XCTAssertTrue(fixture.login)
        child.emit(.init(type: "status", state: "revoked"))
        XCTAssertNil(fixture.saved)
        XCTAssertNil(model.session)
        XCTAssertFalse(fixture.login)
        XCTAssertNil(try fixture.config.provider())
    }

    @MainActor func testSavingWhileConnectedOnlyRefreshesTheBridgeAtExplicitRestart() async throws {
        let fixture = Fixture(try temporaryConfig())
        fixture.saved = DeviceBinding(device: fixture.device)
        let model = fixture.open()
        model.connect()
        try await waitUntil { !model.busy }
        let first = try XCTUnwrap(fixture.children.last)
        first.emit(.init(type: "desktop", state: "ready", url: address))
        first.emit(.init(type: "status", state: "online"))
        first.emit(.init(type: "desktop", state: "connected"))
        XCTAssertFalse(model.needsRestart)
        model.edit()
        model.key = sample
        model.save()
        try await waitUntil { !model.busy }
        XCTAssertTrue(first.running)
        XCTAssertTrue(model.needsRestart)
        XCTAssertEqual(fixture.launches, 0)
        model.restart()
        try await waitUntil { fixture.children.count == 2 }
        let second = try XCTUnwrap(fixture.children.last)
        XCTAssertFalse(first.running)
        XCTAssertEqual(second.initial?.device, fixture.device)
        XCTAssertTrue(fixture.urls.isEmpty)
        first.emit(.init(type: "status", state: "revoked"))
        second.emit(.init(type: "desktop", state: "ready", url: address))
        second.emit(.init(type: "status", state: "online"))
        try await waitUntil { !model.busy }
        XCTAssertEqual(fixture.launches, 1)
        XCTAssertFalse(model.needsRestart)
        XCTAssertTrue(model.session?.connected == true)
        XCTAssertEqual(fixture.saved?.device, fixture.device)
    }

    @MainActor func testLoginNeverAuthorizesOrRestartsAndStopIsDifferentFromQuit() async throws {
        let fixture = Fixture(try temporaryConfig())
        fixture.login = true
        fixture.saved = DeviceBinding(device: fixture.device)
        _ = fixture.open(automatic: true)
        XCTAssertTrue(fixture.children.isEmpty)
        fixture.saved?.login = true
        let model = fixture.open(automatic: true)
        try await waitUntil { !model.busy }
        let child = try XCTUnwrap(fixture.children.last)
        XCTAssertEqual(child.initial?.device, fixture.device)
        XCTAssertTrue(fixture.urls.isEmpty)
        XCTAssertTrue(fixture.prompts.isEmpty)
        XCTAssertEqual(fixture.launches, 0)
        XCTAssertTrue(model.stop(quitting: true))
        XCTAssertTrue(fixture.login)
        XCTAssertFalse(child.running)
        let next = fixture.open(automatic: true)
        try await waitUntil { !next.busy }
        XCTAssertTrue(next.stop())
        XCTAssertFalse(fixture.login)
        XCTAssertEqual(fixture.saved?.login, false)
    }

    @MainActor func testOnlyLogoutRestartAndShutdownQuitWithoutAsking() {
        func quit(_ reason: Int?) -> NSAppleEventDescriptor {
            let event = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: AEEventID(kAEQuitApplication),
                targetDescriptor: nil, returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
            if let reason {
                event.setAttribute(NSAppleEventDescriptor(typeCode: OSType(reason)), forKeyword: AEKeyword(kAEQuitReason))
            }
            return event
        }
        for reason in [kAEReallyLogOut, kAERestart, kAEShutDown] { XCTAssertTrue(AppDelegate.endsLogin(quit(reason))) }
        for event in [nil, quit(nil), quit(kAEQuitAll)] { XCTAssertFalse(AppDelegate.endsLogin(event)) }
    }

    @MainActor func testDisconnectDuringDesktopLookupDoesNotLaunchStandalone() async throws {
        let fixture = Fixture(try temporaryConfig())
        fixture.saved = DeviceBinding(device: fixture.device)
        let model = fixture.open()
        model.connect()
        try await waitUntil { !model.busy }
        let child = try XCTUnwrap(fixture.children.last)
        child.emit(.init(type: "desktop", state: "ready", url: address))
        child.emit(.init(type: "status", state: "online"))
        model.launch = { shared, url, ready in
            XCTAssertTrue(shared)
            XCTAssertEqual(url, address)
            child.emit(.init(type: "status", state: "revoked"))
            XCTAssertFalse(ready())
            throw Problem("模拟桌面拒绝启动")
        }
        model.restart()
        try await waitUntil { !model.busy }
        XCTAssertNil(model.session)
        XCTAssertEqual(fixture.launches, 0)
    }
}
