import Foundation
import Security
import ServiceManagement

struct DeviceBinding: Codable, Equatable {
    let device: Device
    var login = false
}

// The local model key is not a device credential. Device grants never go into Codex's config or defaults.
struct DeviceStore {
    let load: () throws -> DeviceBinding?
    let write: (DeviceBinding?) throws -> Void
    let register: (Bool) throws -> Void
    let registered: () -> Bool

    func save(_ device: Device) throws {
        guard device.valid else { throw Problem("授权信息不完整。") }
        try write(DeviceBinding(device: device))
    }

    // Login is a separate opt-in. A leftover OS entry without a matching saved preference does nothing.
    func setLogin(_ enabled: Bool, for device: Device) throws {
        guard var binding = try load(), binding.device == device, device.valid else {
            throw Problem("请先授权这台电脑。")
        }
        binding.login = enabled
        if enabled {
            try register(true)
            do { try write(binding) }
            catch {
                try? register(false)
                throw error
            }
        } else {
            try write(binding)
            try register(false)
        }
    }

    func forget() throws {
        let removeLogin = (try load())?.login == true
        try write(nil)
        if removeLogin { try register(false) }
    }

    static let current = DeviceStore(load: Keychain.read, write: Keychain.save, register: { enable in
        let service = SMAppService.mainApp
        if enable {
            if service.status != .enabled { try service.register() }
            guard service.status == .enabled else { throw Problem("macOS 尚未允许登录时启动助手。") }
        } else if service.status == .enabled || service.status == .requiresApproval {
            try service.unregister()
        }
    }, registered: { SMAppService.mainApp.status == .enabled })
}

private enum Keychain {
    static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "org.phase.PhaseCodex.remote",
        kSecAttrAccount as String: "device",
        kSecAttrSynchronizable as String: false,
    ]
    static let unavailable = Problem("无法读写本机钥匙串中的设备授权，请检查权限。")

    static func read() throws -> DeviceBinding? {
        var get = query
        get[kSecReturnData as String] = true
        get[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(get as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data,
              let binding = try? JSONDecoder().decode(DeviceBinding.self, from: data), binding.device.valid
        else { throw unavailable }
        return binding
    }

    static func save(_ binding: DeviceBinding?) throws {
        guard let binding else {
            let status = SecItemDelete(query as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw unavailable }
            return
        }
        let values = [kSecValueData as String: try JSONEncoder().encode(binding)]
        var status = SecItemUpdate(query as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            var entry = query
            entry[kSecValueData as String] = values[kSecValueData as String]
            status = SecItemAdd(entry as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw unavailable }
    }
}
