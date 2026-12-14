#!/usr/bin/env swift
// Local AppKit menu bar companion; inspired by MIT BirdMenu.
// The viewer only reads local status; recovery actions run the installed Python companion.
import AppKit
import Foundation

final class MenuApp: NSObject, NSApplicationDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/DadLAN/Inkbird")
    var timer: Timer?
    var recovering = false
    func applicationDidFinishLaunching(_ notification: Notification) {
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in self?.refresh() }
    }
    func refresh() {
        if recovering { return }
        let menu = NSMenu()
        let url = root.appendingPathComponent("status.json")
        let data = try? Data(contentsOf: url)
        let status = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
        if let r = status?["latest"] as? [String: Any],
           let t = r["temperature_c"] as? Double, let h = r["humidity_percent"] as? Double {
            let iso = ISO8601DateFormatter()
            let stamp = (r["timestamp"] as? String).flatMap { iso.date(from: $0) }
            let stale = stamp.map { Date().timeIntervalSince($0) > 900 } ?? true
            item.button?.title = String(format: "%.1f°C · %.0f%%%@",t,h,stale ? " ⚠" : "")
            menu.addItem(withTitle: stale ? "Stale reading — check collector" : "Latest Inkbird reading",action:nil,keyEquivalent:"")
            for (key,label,unit) in [("battery_percent","Battery","%"),("rssi_dbm","Signal"," dBm"),("dew_point_c","Dew point","°C"),("vpd_kpa","VPD"," kPa")] {
                if let val=r[key] as? NSNumber {
                    menu.addItem(withTitle:"\(label): \(val)\(unit)",action:nil,keyEquivalent:"")
                }
            }
            menu.addItem(withTitle:r["timestamp"] as? String ?? "",action:nil,keyEquivalent:"")
        } else {
            item.button?.title = "Inkbird —"
            menu.addItem(withTitle:"No collector data yet",action:nil,keyEquivalent:"")
        }
        menu.addItem(.separator())
        let open=menu.addItem(withTitle:"Open readings and reports",action:#selector(openFolder),keyEquivalent:"o")
        open.target=self
        let recover=menu.addItem(withTitle:"Recover all sensor history",action:#selector(recoverAllHistory),keyEquivalent:"")
        recover.target=self
        let importHistory=menu.addItem(withTitle:"Import Engbird CSV…",action:#selector(recoverHistory),keyEquivalent:"")
        importHistory.target=self
        let quit=menu.addItem(withTitle:"Quit",action:#selector(quitApp),keyEquivalent:"q")
        quit.target=self
        item.menu=menu
    }

    @objc func recoverAllHistory() {
        guard !recovering else { return }
        recovering = true
        item.button?.title = "Inkbird · recovering"
        let process = Process()
        process.executableURL = root.appendingPathComponent("venv/bin/python")
        process.arguments = [root.appendingPathComponent("app/ble_history.py").path, "--root", root.path]
        let outputPipe = Pipe()
        let errorPipe = Pipe()
        process.standardOutput = outputPipe
        process.standardError = errorPipe
        DispatchQueue.global(qos: .utility).async {
            var output = ""
            var errorText = ""
            var success = false
            do {
                try process.run()
                process.waitUntilExit()
                output = String(data: outputPipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
                errorText = String(data: errorPipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
                success = process.terminationStatus == 0
            } catch {
                errorText = "Could not start local recovery. Install the approved collector update first."
            }
            DispatchQueue.main.async {
                self.recovering = false
                self.refresh()
                let alert = NSAlert()
                alert.messageText = success ? "Sensor history recovery" : "History recovery failed"
                alert.informativeText = success ? self.recoverySummary(output: output) : (errorText.isEmpty ? output : errorText)
                alert.addButton(withTitle: "OK")
                alert.runModal()
            }
        }
    }

    func recoverySummary(output: String) -> String {
        guard let data = output.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let status = object["status"] as? String
        else { return output.isEmpty ? "Recovery finished." : output }
        if status == "no_new_history" {
            return "No new unsynced history was found. The sensor's sync pointer is already up to date."
        }
        guard status == "restored" else { return output }
        var lines: [String] = []
        if let restore = object["restore"] as? [String: Any], let inserted = restore["inserted"] as? Int {
            lines.append("Restored \(inserted) missing readings.")
            if let kept = restore["conflicts"] as? Int, kept > 0 {
                lines.append("Preserved \(kept) existing readings that differ from the sensor log.")
            }
        }
        if let provenance = object["provenance"] as? [String: Any],
           let count = provenance["sample_count"] as? Int,
           let interval = provenance["interval"] as? Int {
            lines.append("Validated \(count) measured samples at a \(interval / 60)-minute recording interval.")
        }
        if let url = object["public_url"] as? String, !url.isEmpty {
            lines.append("The existing dashboard feed has been republished.")
        }
        if let publishError = object["publish_error"] as? String {
            lines.append("The local restore succeeded, but publication failed (\(publishError)).")
        }
        return lines.isEmpty ? output : lines.joined(separator: "\n")
    }

    @objc func recoverHistory() {
        let picker = NSOpenPanel()
        picker.title = "Select office Inkbird Engbird history CSV"
        picker.allowedFileTypes = ["csv"]
        picker.allowsMultipleSelection = false
        picker.canChooseDirectories = false
        NSApp.activate(ignoringOtherApps: true)
        guard picker.runModal() == .OK, let file = picker.url else { return }
        let confirm = NSAlert()
        confirm.messageText = "Restore measured office history?"
        confirm.informativeText = "Confirm this CSV came from your office IBS-TH2 Plus and the same probe as the collector. Unlabelled temperatures are interpreted as Celsius and local timestamps as Australia/Sydney. Explicit units and offsets take precedence. Existing observations are retained; restored measurements may appear on the existing public temperature dashboard."
        confirm.addButton(withTitle: "Restore readings")
        confirm.addButton(withTitle: "Cancel")
        guard confirm.runModal() == .alertFirstButtonReturn else { return }
        let process = Process()
        process.executableURL = root.appendingPathComponent("venv/bin/python")
        process.arguments = [root.appendingPathComponent("app/recovery_preview.py").path,
                             "restore",root.appendingPathComponent("readings.sqlite3").path,file.path,
                             "--timezone","Australia/Sydney","--units","C","--confirm-office-probe"]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        item.button?.title = "Inkbird · recovering"
        DispatchQueue.global(qos: .utility).async {
            var message: String
            var success = false
            do {
                try process.run()
                let bytes = pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                success = process.terminationStatus == 0
                message = success ? (String(data: bytes, encoding: .utf8) ?? "Review collector history.") : "Restore failed. Check CSV columns, timestamps and measurements. For details use the local recovery CLI."
            } catch { message = "Could not start local recovery. Install the approved collector update first." }
            DispatchQueue.main.async {
                let alert = NSAlert()
                alert.messageText = success ? "Local history restored" : "History not restored"
                alert.informativeText = message
                alert.addButton(withTitle: "OK")
                alert.runModal()
                self.refresh()
            }
        }
    }

    @objc func openFolder() { NSWorkspace.shared.open(root) }
    @objc func quitApp() { NSApplication.shared.terminate(nil) }
}
let app=NSApplication.shared
let delegate=MenuApp()
app.setActivationPolicy(.accessory)
app.delegate=delegate
app.run()
