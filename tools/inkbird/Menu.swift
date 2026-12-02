#!/usr/bin/env swift
// Local read-only AppKit menu bar companion; inspired by MIT BirdMenu.
// No Bluetooth permissions or network access required by this viewer.
import AppKit
import Foundation

final class MenuApp: NSObject, NSApplicationDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/DadLAN/Inkbird")
    var timer: Timer?
    func applicationDidFinishLaunching(_ notification: Notification) {
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in self?.refresh() }
    }
    func refresh() {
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
        let quit=menu.addItem(withTitle:"Quit",action:#selector(quitApp),keyEquivalent:"q")
        quit.target=self
        item.menu=menu
    }
    @objc func openFolder() { NSWorkspace.shared.open(root) }
    @objc func quitApp() { NSApplication.shared.terminate(nil) }
}
let app=NSApplication.shared
let delegate=MenuApp()
app.setActivationPolicy(.accessory)
app.delegate=delegate
app.run()
