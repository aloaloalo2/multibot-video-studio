// The native preview of the Mac app (user, 5 December 2026: «роби повноцінну програму»): a long-running process that
// draws any frame of a prepared window (gpu-project.json from gpu_prepare.py, see backend/native_preview.py) with the
// export's own Composer (gpu_compose.swift), so what the preview shows is what «Експорт MP4» writes.
//
// It listens on a WebSocket at 127.0.0.1 (a free port, printed as {"port": N} on the first line of stdout) and answers
// only a client that sends the token it was started with (env PREVIEW_TOKEN). Messages are JSON text:
//   {"type":"hello","token":"…"}                                  → {"type":"ready"}
//   {"type":"frame","id":7,"project":"/…/gpu-project.json","time":83.4,"width":1280}
//        → a binary message: 4 bytes id (little endian) + JPEG of that moment, or {"type":"error","id":7,"error":"…"}
// Only the newest frame request is drawn: a request that arrives while a frame is being drawn replaces the waiting one,
// so scrubbing never builds a queue. Playing forward reuses the open video readers; any jump opens them again at the
// new moment. Projects are read only from under PREVIEW_ROOT (the studio's data folder).
// Built as main.swift together with gpu_compose.swift (backend/native_preview.py build_engine).
import Foundation
import AVFoundation
import CoreImage
import CoreVideo
import Metal
import Network
import ImageIO

let env = ProcessInfo.processInfo.environment
let token = env["PREVIEW_TOKEN"] ?? ""
let allowedRoot = (env["PREVIEW_ROOT"].map { URL(fileURLWithPath: $0).standardizedFileURL.path } ?? "")
if token.count < 16 || allowedRoot.isEmpty { fail("PREVIEW_TOKEN and PREVIEW_ROOT are required") }
let device: MTLDevice = { if let found = MTLCreateSystemDefaultDevice() { return found }; fail("Metal unavailable") }()
let context = CIContext(mtlDevice: device, options: [.cacheIntermediates: false, .workingColorSpace: NSNull()])
let deviceSpace = CGColorSpaceCreateDeviceRGB()

// One prepared window: its scenes and, for the scene in use, its open video readers and the frame they stand at.
final class Window {
    let project: Project
    let composer: Composer
    var sceneIndex = -1
    var readers: [Int: VideoSource] = [:]
    var lastLocal = -1
    init(_ project: Project) {
        self.project = project
        composer = Composer(width: project.width, height: project.height, fps: Double(project.fps))
    }
    func close() { for reader in readers.values { reader.close() }; readers = [:]; sceneIndex = -1; lastLocal = -1 }

    // The scene holding the moment and the frame inside it, counted the way the export counts them: the moment's frame
    // is the nearest one (render.frame_index, the still's and the timeline's rule), scenes start on whole frames.
    func locate(_ time: Double) -> (Int, Int)? {
        let fps = Double(project.fps)
        let wanted = Int((time * fps + 0.5 + 1e-8).rounded(.down))
        for (index, scene) in project.scenes.enumerated() {
            let first = Int((scene.start * fps).rounded())
            let last = Int((scene.end * fps).rounded())
            if wanted >= first && wanted < last { return (index, wanted - first) }
        }
        return nil
    }

    func frame(_ time: Double) throws -> CIImage {
        guard let (index, local) = locate(time) else { throw ComposeError(description: "Цей момент поза підготовленим вікном") }
        let scene = project.scenes[index]
        let fps = Double(project.fps)
        // forward within a scene and less than two seconds ahead: the readers go on; otherwise they open at the moment
        if index != sceneIndex || local < lastLocal || local - lastLocal > Int(fps * 2) {
            for reader in readers.values { reader.close() }
            readers = [:]
            for (layerIndex, layer) in scene.layers.enumerated() where layer.kind == "video" {
                let at = layer.trim_start + Double(local) / fps
                readers[layerIndex] = try SequentialVideo(layer.source, at, scene.end - scene.start - Double(local) / fps + 1, fps)
            }
            sceneIndex = index
        }
        lastLocal = local
        return try composer.frame(scene, local, readers)
    }
}

var windows: [String: Window] = [:]
var windowOrder: [String] = []
func window(_ path: String) throws -> Window {
    let clean = URL(fileURLWithPath: path).standardizedFileURL.path
    guard clean.hasPrefix(allowedRoot + "/"), clean.hasSuffix("/gpu-project.json") else { throw ComposeError(description: "Цей файл рушій не читає") }
    if let found = windows[clean] {
        windowOrder.removeAll { $0 == clean }; windowOrder.append(clean)
        return found
    }
    let project = try JSONDecoder().decode(Project.self, from: Data(contentsOf: URL(fileURLWithPath: clean)))
    let opened = Window(project)
    windows[clean] = opened; windowOrder.append(clean)
    while windowOrder.count > 4 { let old = windowOrder.removeFirst(); windows[old]?.close(); windows[old] = nil }
    return opened
}

func jpeg(_ image: CIImage, _ width: Int, _ project: Project) throws -> Data {
    let target = max(64, min(width, project.width))
    let scale = Double(target) / Double(project.width)
    let size = CGRect(x: 0, y: 0, width: target, height: max(2, Int((Double(project.height) * scale).rounded())))
    let picture = image.cropped(to: CGRect(x: 0, y: 0, width: project.width, height: project.height))
        .transformed(by: CGAffineTransform(scaleX: scale, y: scale))
    // the export's own pixels, with no colour conversion (gpu_render.swift renders into device RGB the same way): a
    // colour-managed JPEG darkened the light tones and lifted the dark ones against the export
    guard let bitmap = context.createCGImage(picture, from: size, format: .RGBA8, colorSpace: deviceSpace) else {
        throw ComposeError(description: "Не вдалося намалювати кадр")
    }
    let data = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(data, "public.jpeg" as CFString, 1, nil) else {
        throw ComposeError(description: "Не вдалося закодувати кадр")
    }
    CGImageDestinationAddImage(destination, bitmap, [kCGImageDestinationLossyCompressionQuality: 0.86] as CFDictionary)
    guard CGImageDestinationFinalize(destination) else { throw ComposeError(description: "Не вдалося закодувати кадр") }
    return data as Data
}

// --- the WebSocket ---------------------------------------------------------------------------------------------------

struct Request { let id: UInt32; let project: String; let time: Double; let width: Int }
let drawing = DispatchQueue(label: "preview-engine.draw")
var pending: Request? = nil
var busy = false
let lock = NSLock()

final class Client {
    let connection: NWConnection
    var trusted = false
    init(_ connection: NWConnection) { self.connection = connection }

    func send(text: String) {
        let meta = NWProtocolWebSocket.Metadata(opcode: .text)
        connection.send(content: Data(text.utf8), contentContext: NWConnection.ContentContext(identifier: "text", metadata: [meta]), isComplete: true, completion: .idempotent)
    }
    func send(binary: Data) {
        let meta = NWProtocolWebSocket.Metadata(opcode: .binary)
        connection.send(content: binary, contentContext: NWConnection.ContentContext(identifier: "frame", metadata: [meta]), isComplete: true, completion: .idempotent)
    }
    func json(_ value: [String: Any]) {
        if let data = try? JSONSerialization.data(withJSONObject: value), let text = String(data: data, encoding: .utf8) { send(text: text) }
    }

    func receive() {
        connection.receiveMessage { [weak self] data, _, _, error in
            guard let self else { return }
            if error != nil { self.connection.cancel(); return }
            if let data, let message = try? JSONSerialization.jsonObject(with: data) as? [String: Any] { self.handle(message) }
            self.receive()
        }
    }

    func handle(_ message: [String: Any]) {
        let type = message["type"] as? String ?? ""
        if type == "hello" {
            trusted = (message["token"] as? String) == token
            if trusted { json(["type": "ready", "device": device.name]) } else { connection.cancel() }
            return
        }
        guard trusted else { connection.cancel(); return }
        if type == "frame", let project = message["project"] as? String, let time = message["time"] as? Double {
            let request = Request(id: UInt32(truncatingIfNeeded: (message["id"] as? Int) ?? 0), project: project, time: time,
                                  width: (message["width"] as? Int) ?? 1280)
            lock.lock(); pending = request; let start = !busy; busy = true; lock.unlock()
            if start { drawing.async { self.drain() } }
        }
    }

    func drain() {
        while true {
            lock.lock()
            guard let request = pending else { busy = false; lock.unlock(); return }
            pending = nil
            lock.unlock()
            autoreleasepool {
                do {
                    let opened = try window(request.project)
                    let data = try jpeg(try opened.frame(request.time), request.width, opened.project)
                    var id = request.id.littleEndian
                    send(binary: Data(bytes: &id, count: 4) + data)
                } catch {
                    json(["type": "error", "id": Int(request.id), "error": "\(error)"])
                }
            }
        }
    }
}

let parameters = NWParameters.tcp
let websocket = NWProtocolWebSocket.Options()
websocket.autoReplyPing = true
websocket.maximumMessageSize = 1 << 20
parameters.defaultProtocolStack.applicationProtocols.insert(websocket, at: 0)
parameters.requiredLocalEndpoint = NWEndpoint.hostPort(host: "127.0.0.1", port: .any)
let listener = try NWListener(using: parameters)
var clients: [ObjectIdentifier: Client] = [:]
listener.newConnectionHandler = { connection in
    let client = Client(connection)
    clients[ObjectIdentifier(client)] = client
    connection.stateUpdateHandler = { state in
        switch state {
        case .failed, .cancelled: DispatchQueue.main.async { clients[ObjectIdentifier(client)] = nil }
        default: break
        }
    }
    connection.start(queue: .main)
    client.receive()
}
listener.stateUpdateHandler = { state in
    switch state {
    case .ready:
        print("{\"port\": \(listener.port?.rawValue ?? 0)}"); fflush(stdout)
    case .failed(let error):
        fail("Preview engine stopped: \(error)")
    default: break
    }
}
listener.start(queue: .main)
// the app that started it goes away: so does the engine
let parent = getppid()
Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { _ in if getppid() != parent { exit(0) } }
RunLoop.main.run()
