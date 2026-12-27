import Foundation
import Darwin

struct ConfigStore {
    let folder: URL
    let system: URL
    var config: URL { folder.appendingPathComponent("config.toml") }

    init(folder: URL, system: URL) {
        self.folder = folder
        self.system = system
    }

    static func current() throws -> ConfigStore {
        let home = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".codex")
        let custom = ProcessInfo.processInfo.environment["CODEX_HOME"] ?? ""
        guard geteuid() != 0, custom.isEmpty || custom == home.path || custom == home.path + "/" else {
            throw Problem("请使用普通用户和默认的 .codex 目录。")
        }
        return ConfigStore(folder: home, system: URL(fileURLWithPath: "/etc/codex"))
    }

    private let io = Problem("无法安全读写 .codex 配置。请检查文件权限、链接和大小。")
    private let changed = Problem("配置已被其他程序修改，请重新打开助手后核对。")

    private func read(_ file: URL, writable: Bool = false) throws -> Data? {
        let fd = open(file.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        if fd < 0 {
            if errno == ENOENT { return nil }
            throw io
        }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? handle.close() }
        var info = stat()
        let limit = 4 * 1024 * 1024
        guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_size <= limit,
              !writable || (info.st_uid == geteuid() && info.st_nlink == 1 && info.st_mode & 0o200 != 0) else { throw io }
        let data = try handle.read(upToCount: limit + 1) ?? Data()
        guard data.count == info.st_size, data.count <= limit else { throw io }
        return data
    }

    private func text(_ data: Data?) throws -> String {
        // Foundation's String(data:encoding:) strips a leading UTF-8 BOM on macOS.
        let bytes = data ?? Data()
        let value = String(decoding: bytes, as: UTF8.self)
        guard value.utf8.elementsEqual(bytes) else { throw io }
        return value
    }

    private func checkFolder() throws {
        var info = stat()
        if lstat(folder.path, &info) != 0 {
            if errno == ENOENT { return }
            throw io
        }
        guard info.st_mode & S_IFMT == S_IFDIR, info.st_uid == geteuid(),
              info.st_mode & 0o022 == 0 else { throw io }
    }

    func provider() throws -> Provider? {
        try checkFolder()
        return try Provider.read(text(read(config)))
    }

    func save(site: Site, key: String, fast: Bool, adding: Features, expected: Provider?) throws {
        try checkFolder()
        let original = try read(config, writable: true)
        let previous = try text(original)
        guard try Provider.read(previous) == expected else { throw changed }
        let next = try Provider.edit(previous, site: site, key: key, fast: fast, adding: adding)
        for name in ["config.toml", "requirements.toml"] {
            if let data = try read(system.appendingPathComponent(name)) {
                try Provider.checkOther(text(data), policy: name == "requirements.toml")
            }
        }
        let fm = FileManager.default
        try fm.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try checkFolder()
        for file in try fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            where file.lastPathComponent.hasSuffix(".config.toml") {
            try Provider.checkOther(text(read(file)), policy: false)
        }
        let output = Data(next.utf8)
        guard output != original else { return }
        guard output.count <= 4 * 1024 * 1024 else { throw io }
        // A unique owner-only staging file becomes the previous file's backup on swap.
        let stage = folder.appendingPathComponent("config.toml.\(UUID().uuidString).phase.bak")
        let fd = open(stage.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard fd >= 0 else { throw io }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        var keep = false
        defer {
            try? handle.close()
            if !keep { try? fm.removeItem(at: stage) }
        }
        try handle.write(contentsOf: output)
        try handle.synchronize()
        try handle.close()
        guard try read(config, writable: true) == original else { throw changed }
        if let original {
            guard renamex_np(stage.path, config.path, UInt32(RENAME_SWAP)) == 0 else { throw io }
            keep = true
            do {
                // A racing editor may have saved between the last comparison and the swap.
                guard try read(stage, writable: true) == original else { throw changed }
                try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: stage.path)
            } catch {
                if (try? read(config)) == output,
                   renamex_np(stage.path, config.path, UInt32(RENAME_SWAP)) == 0 {
                    keep = false
                }
                throw Problem("保存时发生冲突。请核对 config.toml 和同目录的 .phase.bak 备份。")
            }
        } else {
            guard renamex_np(stage.path, config.path, UInt32(RENAME_EXCL)) == 0 else { throw changed }
            keep = true
        }
    }
}
