import SwiftUI
import AppKit

struct AssistantView: View {
    @ObservedObject var model: Assistant
    @Environment(\.controlActiveState) private var active
    @FocusState private var editingKey: Bool

    private var title: String {
        switch model.page {
        case .local: return "本地 Codex"
        case .settings: return "Phase 设置"
        case .update: return "有可用的配置更新"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 40, height: 40)
                Text(title).font(.title2.bold())
                Spacer()
                if model.busy { ProgressView().controlSize(.small) }
                tool("info.circle", "关于助手") { NSApp.orderFrontStandardAboutPanel(nil) }
            }
            Group {
                switch model.page {
                case .local: local
                case .settings: settings
                case .update: update
                }
            }.disabled(model.busy)
            if !model.error.isEmpty {
                Label(model.error, systemImage: "exclamationmark.triangle").foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(24)
        .frame(width: 508)
        .fixedSize(horizontal: false, vertical: true)
        .onChange(of: active) { state in if state != .key { model.reveal = false } }
    }

    private func tool(_ symbol: String, _ label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { Image(systemName: symbol).frame(width: 20, height: 20) }
            .buttonStyle(.borderless).help(label).accessibilityLabel(label)
    }

    private func card<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 12, content: content)
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 16))
            .overlay {
                RoundedRectangle(cornerRadius: 16)
                    .strokeBorder(Color(nsColor: .separatorColor), lineWidth: 0.5)
                    .allowsHitTesting(false)
            }
    }

    private func paste(_ value: Binding<String>, label: String) -> some View {
        tool("doc.on.clipboard", label) {
            if let text = NSPasteboard.general.string(forType: .string) {
                value.wrappedValue = text.trimmingCharacters(in: .whitespacesAndNewlines)
            }
        }
    }

    @ViewBuilder private var local: some View {
        card {
            Text("接口地址").bold()
            HStack {
                if model.provider != nil {
                    Text(model.endpoint).textSelection(.enabled)
                    Spacer()
                    Image(systemName: "lock").foregroundStyle(.secondary)
                } else {
                    TextField("粘贴 Phase 接口地址", text: $model.endpoint)
                    paste($model.endpoint, label: "粘贴接口地址")
                }
            }
            Divider()
            HStack {
                Text(model.configured ? "新密钥" : "个人密钥").bold()
                Spacer()
                Button("网页领取 ↗") { model.openSite() }.buttonStyle(.link)
            }
            HStack {
                let prompt = model.configured ? "不换密钥可留空" : "粘贴个人密钥"
                if model.reveal {
                    TextField(prompt, text: $model.key).focused($editingKey)
                } else {
                    SecureField(prompt, text: $model.key).focused($editingKey)
                }
                if !model.key.isEmpty {
                    tool(model.reveal ? "eye.slash" : "eye", model.reveal ? "隐藏密钥" : "显示密钥") {
                        model.reveal.toggle()
                        editingKey = true
                    }
                }
                paste($model.key, label: "粘贴密钥")
            }
            Divider()
            Toggle("显示桌面版 Fast 按钮", isOn: $model.fast).toggleStyle(.switch)
            Text("开启后需要登录 ChatGPT。是否加速由你在每条对话里选择。").foregroundStyle(.secondary)
        }.textFieldStyle(.roundedBorder).controlSize(.large)
        Text("密钥保存在仅本人可读的 Codex 配置中。首次配置或换钥后，新对话使用 Phase，已有对话保留原提供商。")
            .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        HStack {
            Button(model.configured || model.binding != nil ? "返回" : "只用远程") { model.settings() }
            Spacer()
            Button("下一步") { model.save() }.keyboardShortcut(.defaultAction)
        }.controlSize(.large)
    }

    @ViewBuilder private var update: some View {
        card {
            if model.offered.contains(.socket) { Label("启用增量传输，减少长对话重复上传", systemImage: "arrow.triangle.2.circlepath") }
            if model.offered.contains(.tools) { Label("启用画图和联网搜索", systemImage: "photo") }
            Text("保留现有密钥、默认提供商和 Fast 选择。").foregroundStyle(.secondary)
        }
        HStack {
            Button("暂不更新") { model.settings() }
            Spacer()
            Button("下一步") { model.save() }.keyboardShortcut(.defaultAction)
        }.controlSize(.large)
    }

    @ViewBuilder private var settings: some View {
        card {
            HStack {
                Label("本地 Codex", systemImage: "desktopcomputer").bold()
                Spacer()
                tool("pencil", "本地设置与更换密钥") { model.edit() }.disabled(!model.canEdit)
            }
            Text(model.configured ? "已配置 Phase · \(model.provider?.site.origin ?? "")" : "未配置 Phase")
                .foregroundStyle(.secondary).textSelection(.enabled)
        }
        card {
            Toggle(isOn: Binding(get: { model.session != nil }, set: { enabled in
                if enabled { model.connect() } else { model.stop() }
            })) { Label("远程连接", systemImage: "iphone.and.arrow.forward").bold() }.toggleStyle(.switch)
            Text("授权后，本人可在网页查看和接续这台 Mac 上的对话，包括个人订阅的历史。")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                if model.session == nil {
                    TextField("粘贴 Phase 站点或接口地址", text: $model.origin)
                        .textFieldStyle(.roundedBorder).controlSize(.large)
                    paste($model.origin, label: "粘贴 Phase 站点")
                } else {
                    Text(model.origin).textSelection(.enabled)
                    Spacer()
                    Image(systemName: "lock").foregroundStyle(.secondary)
                }
            }
            if let link = model.session {
                HStack {
                    Label {
                        Text(link.status)
                    } icon: {
                        Image(systemName: link.online ? "checkmark.circle.fill" : "clock")
                            .foregroundColor(link.online ? .green : .secondary)
                    }
                    Spacer()
                    if link.online { Button("打开对话 ↗") { model.openSite(history: true) }.buttonStyle(.link) }
                }
            }
            if let binding = model.binding, binding.device.site == model.origin {
                Text(binding.device.label + " · " + binding.device.member).lineLimit(2)
                if let link = model.session {
                    Text(link.connected ? "ChatGPT 已连接" : "ChatGPT 未连接").foregroundStyle(.secondary)
                }
                if binding.login || model.session?.device == binding.device {
                    Divider()
                    Toggle("登录 Mac 时自动连接", isOn: Binding(get: { binding.login }, set: model.setLogin))
                        .toggleStyle(.switch)
                }
            }
        }
        if model.needsRestart {
            Text(model.session == nil ? "重启后应用本地设置。当前任务可能中断，请先保存。" : "重启后可接续桌面对话。当前任务可能中断，请先保存。")
                .foregroundStyle(.secondary)
        }
        HStack {
            Spacer()
            if model.needsRestart {
                Button("稍后重启") { model.close() }.keyboardShortcut(.defaultAction)
                Button("重启 ChatGPT") { model.restart() }.disabled(!model.canRestart)
            } else {
                Button("完成") { model.close() }.keyboardShortcut(.defaultAction)
            }
        }.controlSize(.large)
    }
}
