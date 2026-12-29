import AppKit
import Carbon
import Combine
import SwiftUI

@main
enum PhaseCodexApp {
    @MainActor static func main() {
        signal(SIGPIPE, SIG_IGN)
        let application = NSApplication.shared
        let delegate = AppDelegate()
        application.delegate = delegate
        withExtendedLifetime(delegate) { application.run() }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let model = Assistant()
    private var window: NSWindow!
    private var item: NSStatusItem?
    private var status: AnyCancellable?
    private var suggestion: URL?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let event = NSAppleEventManager.shared().currentAppleEvent
        let automatic = event?.paramDescriptor(forKeyword: AEKeyword(keyAEPropData))?.enumCodeValue == OSType(keyAELaunchedAsLogInItem)
        if let id = Bundle.main.bundleIdentifier,
           let previous = NSRunningApplication.runningApplications(withBundleIdentifier: id).first(where: {
               $0.processIdentifier != ProcessInfo.processInfo.processIdentifier && !$0.isTerminated
           }) {
            if !automatic {
                previous.activate(options: [.activateAllWindows])
                if previous.bundleURL != Bundle.main.bundleURL {
                    let alert = NSAlert()
                    alert.messageText = "另一个版本的助手正在运行"
                    alert.informativeText = "请在菜单栏中退出旧助手后再打开这一份。"
                    alert.runModal()
                }
            }
            NSApp.terminate(nil)
            return
        }
        installMenu()
        if let icon = Bundle.main.url(forResource: "phase-codex", withExtension: "svg"),
           let image = NSImage(contentsOf: icon) {
            NSApp.applicationIconImage = image
        }
        let controller = NSHostingController(rootView: AssistantView(model: model))
        controller.sizingOptions = [.minSize, .maxSize, .preferredContentSize]
        window = NSWindow(contentViewController: controller)
        window.title = "Phase 配置助手"
        window.styleMask = [.titled, .closable, .miniaturizable]
        window.isReleasedWhenClosed = false
        window.delegate = self
        model.show = { [weak self] in self?.showWindow() }
        model.close = { [weak self] in self?.window.performClose(nil) }
        model.confirm = { title, detail, action in
            let alert = NSAlert()
            alert.messageText = title
            alert.informativeText = detail
            alert.alertStyle = .warning
            alert.addButton(withTitle: "取消")
            alert.addButton(withTitle: action)
            return alert.runModal() == .alertSecondButtonReturn
        }
        status = model.$session.sink { [weak self] link in self?.refreshMenu(link) }
        model.load(automatic: automatic)
        if automatic { NSApp.setActivationPolicy(.accessory) }
        if let suggestion { model.suggest(suggestion) }
        if !automatic {
            window.setContentSize(controller.view.fittingSize) // still empty here, so it would grow from the middle
            window.center()
            showWindow()
        }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        guard urls.count == 1, let url = urls.first, Site.suggestion(url) != nil else { return }
        if window == nil { suggestion = url; return }
        model.suggest(url)
        showWindow()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if Self.endsLogin(NSAppleEventManager.shared().currentAppleEvent) { return .terminateNow }
        return model.stop(quitting: true) ? .terminateNow : .terminateCancel
    }

    // A question here would cancel the logout, restart or shutdown. The bridge ends with this process.
    static func endsLogin(_ event: NSAppleEventDescriptor?) -> Bool {
        let reason = event?.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason))?.typeCodeValue
        return [kAEReallyLogOut, kAERestart, kAEShutDown].contains { reason == $0 }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if model.busy { return false }
        model.reveal = false
        if model.session != nil {
            model.settings()
            window.orderOut(nil)
            NSApp.setActivationPolicy(.accessory)
            return false
        }
        return true
    }

    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
    func windowDidResignKey(_ notification: Notification) { model.reveal = false }
    func windowDidMiniaturize(_ notification: Notification) { model.reveal = false }

    @objc private func showWindow() {
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func stopRemote() {
        if model.stop() { showWindow() }
    }

    private func refreshMenu(_ link: Connection?) {
        guard let link else {
            if let item { NSStatusBar.system.removeStatusItem(item) }
            item = nil
            return
        }
        if item == nil {
            let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
            let icon = NSApp.applicationIconImage.copy() as? NSImage
            icon?.size = NSSize(width: 18, height: 18)
            status.button?.image = icon
            let menu = NSMenu()
            menu.addItem(withTitle: "打开助手", action: #selector(showWindow), keyEquivalent: "").target = self
            menu.addItem(withTitle: "关闭远程", action: #selector(stopRemote), keyEquivalent: "").target = self
            menu.addItem(.separator())
            menu.addItem(withTitle: "退出助手", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
            status.menu = menu
            item = status
        }
        item?.button?.toolTip = "Phase · " + (link.connected && link.online ? "ChatGPT 已连接" : link.status)
    }

    private func installMenu() {
        let bar = NSMenu()
        let app = NSMenu()
        bar.addItem(withTitle: "PhaseCodex", action: nil, keyEquivalent: "").submenu = app
        app.addItem(withTitle: "关于助手", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "退出助手", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenu(title: "编辑")
        bar.addItem(withTitle: edit.title, action: nil, keyEquivalent: "").submenu = edit
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = bar
    }
}
