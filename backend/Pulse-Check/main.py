#!/usr/bin/env python3
"""
Pulse-Check-API: Dead Man's Switch Monitoring System
Pure Python REST API using only http.server and threading modules.
No external dependencies required.
"""

import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Lock, Timer
from urllib.parse import urlparse


# GLOBAL STATE - Thread-safe in-memory store

monitors = {}
store_lock = Lock()


# HTTP REQUEST HANDLER


class PulseCheckHandler(BaseHTTPRequestHandler):
    """HTTP request handler for Pulse-Check API endpoints."""

    def send_json(self, status_code, data):
        """
        Send a JSON response with proper headers.
        
        Args:
            status_code: HTTP status code (e.g., 200, 201, 404, 409)
            data: Dictionary to serialize as JSON
        """
        json_data = json.dumps(data)
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(json_data))
        self.end_headers()
        self.wfile.write(json_data.encode("utf-8"))

    def read_body(self):
        """
        Read and parse JSON from request body.
        
        Returns:
            dict: Parsed JSON data, or empty dict if body is empty
        """
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            return {}
        try:
            body = self.rfile.read(content_length)
            return json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, ValueError):
            return {}

    def fire_alert(self, monitor_id):
        """
        Fire an alert when a monitor's timer expires.
        
        Args:
            monitor_id: The ID of the monitor that expired
        """
        timestamp = datetime.utcnow().isoformat()
        alert_data = {
            "ALERT": f"Device {monitor_id} is down!",
            "time": timestamp
        }
        print(json.dumps(alert_data))
        
        # Update monitor status to "down"
        with store_lock:
            if monitor_id in monitors:
                monitors[monitor_id]["status"] = "down"
                monitors[monitor_id]["timer_thread"] = None
                monitors[monitor_id]["missed_heartbeats"] += 1

    def do_POST(self):
        """Handle POST requests to create monitors, send heartbeats, or pause."""
        path = urlparse(self.path).path
        parts = path.strip("/").split("/")

        try:
            if len(parts) == 1 and parts[0] == "monitors":
                # POST /monitors - Create a new monitor
                self.create_monitor()
            elif len(parts) == 3 and parts[0] == "monitors" and parts[2] == "heartbeat":
                # POST /monitors/{id}/heartbeat - Reset timer
                monitor_id = parts[1]
                self.heartbeat_monitor(monitor_id)
            elif len(parts) == 3 and parts[0] == "monitors" and parts[2] == "pause":
                # POST /monitors/{id}/pause - Pause monitor
                monitor_id = parts[1]
                self.pause_monitor(monitor_id)
            else:
                self.send_json(404, {"error": "Endpoint not found"})
        except Exception as e:
            self.send_json(500, {"error": f"Internal server error: {str(e)}"})

    def do_GET(self):
        """Handle GET requests to retrieve monitor status."""
        path = urlparse(self.path).path
        parts = path.strip("/").split("/")

        try:
            if len(parts) == 1 and parts[0] == "monitors":
                # GET /monitors - List all monitors
                self.list_monitors()
            elif len(parts) == 2 and parts[0] == "monitors":
                # GET /monitors/{id} - Get single monitor
                monitor_id = parts[1]
                self.get_monitor(monitor_id)
            else:
                self.send_json(404, {"error": "Endpoint not found"})
        except Exception as e:
            self.send_json(500, {"error": f"Internal server error: {str(e)}"})

    def create_monitor(self):
        """POST /monitors - Create a new monitor with a countdown timer."""
        body = self.read_body()
        
        monitor_id = body.get("id")
        timeout = body.get("timeout")
        alert_email = body.get("alert_email")

        if not monitor_id or not timeout or not alert_email:
            self.send_json(400, {"error": "Missing required fields: id, timeout, alert_email"})
            return

        with store_lock:
            if monitor_id in monitors:
                self.send_json(409, {"error": "Monitor with this ID already exists"})
                return

            # Create timer that will fire the alert
            def alert_callback():
                self.fire_alert(monitor_id)

            timer = Timer(timeout, alert_callback)
            timer.daemon = True
            timer.start()

            # Store monitor in dict
            monitors[monitor_id] = {
                "timeout": timeout,
                "alert_email": alert_email,
                "status": "active",
                "last_heartbeat": datetime.utcnow().isoformat(),
                "created_at": datetime.utcnow().isoformat(),
                "timer_thread": timer,
                "missed_heartbeats": 0
            }

        self.send_json(201, {
            "message": "Monitor created",
            "id": monitor_id,
            "timeout": timeout
        })

    def heartbeat_monitor(self, monitor_id):
        """POST /monitors/{id}/heartbeat - Reset the countdown timer."""
        with store_lock:
            if monitor_id not in monitors:
                self.send_json(404, {"error": "Monitor not found"})
                return

            monitor = monitors[monitor_id]

            if monitor["status"] == "down":
                self.send_json(410, {"error": "Monitor has already expired. Please re-register."})
                return

            # Cancel existing timer if any
            if monitor["timer_thread"] is not None:
                monitor["timer_thread"].cancel()

            # Start a new timer with the same timeout
            def alert_callback():
                self.fire_alert(monitor_id)

            timeout = monitor["timeout"]
            timer = Timer(timeout, alert_callback)
            timer.daemon = True
            timer.start()

            monitor["timer_thread"] = timer
            monitor["last_heartbeat"] = datetime.utcnow().isoformat()

            if monitor["status"] == "paused":
                monitor["status"] = "active"
                self.send_json(200, {
                    "message": "Monitor resumed and timer reset",
                    "id": monitor_id
                })
            else:
                self.send_json(200, {
                    "message": "Heartbeat received. Timer reset.",
                    "id": monitor_id
                })

    def pause_monitor(self, monitor_id):
        """POST /monitors/{id}/pause - Pause the monitor (stop timer without alert)."""
        with store_lock:
            if monitor_id not in monitors:
                self.send_json(404, {"error": "Monitor not found"})
                return

            monitor = monitors[monitor_id]

            if monitor["status"] == "paused":
                self.send_json(200, {"message": "Monitor is already paused"})
                return

            # Cancel the timer
            if monitor["timer_thread"] is not None:
                monitor["timer_thread"].cancel()
                monitor["timer_thread"] = None

            monitor["status"] = "paused"

            self.send_json(200, {
                "message": "Monitor paused. No alerts will fire.",
                "id": monitor_id
            })

    def get_monitor(self, monitor_id):
        """GET /monitors/{id} - Get the status of a single monitor."""
        with store_lock:
            if monitor_id not in monitors:
                self.send_json(404, {"error": "Monitor not found"})
                return

            monitor = monitors[monitor_id]
            response = {
                "id": monitor_id,
                "status": monitor["status"],
                "timeout": monitor["timeout"],
                "alert_email": monitor["alert_email"],
                "last_heartbeat": monitor["last_heartbeat"],
                "created_at": monitor["created_at"],
                "missed_heartbeats": monitor["missed_heartbeats"]
            }

            self.send_json(200, response)

    def list_monitors(self):
        """GET /monitors - List all monitors and their statuses."""
        with store_lock:
            monitor_list = []
            for monitor_id, monitor_data in monitors.items():
                monitor_list.append({
                    "id": monitor_id,
                    "status": monitor_data["status"],
                    "timeout": monitor_data["timeout"],
                    "alert_email": monitor_data["alert_email"],
                    "last_heartbeat": monitor_data["last_heartbeat"],
                    "created_at": monitor_data["created_at"],
                    "missed_heartbeats": monitor_data["missed_heartbeats"]
                })

            response = {
                "monitors": monitor_list,
                "total": len(monitor_list)
            }

            self.send_json(200, response)

    def log_message(self, format, *args):
        """Suppress default HTTP server logging."""
        pass



# SERVER SETUP AND EXECUTION


def run_server():
    """Start the HTTP server on localhost:8000."""
    server_address = ("localhost", 8000)
    httpd = HTTPServer(server_address, PulseCheckHandler)
    print("Watchdog Sentinel running on http://localhost:8000")
    print("Press Ctrl+C to stop the server...")
    
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n\nShutting down server...")
        
        # Cancel all active timers
        with store_lock:
            for monitor_id, monitor in monitors.items():
                if monitor["timer_thread"] is not None:
                    monitor["timer_thread"].cancel()
        
        httpd.server_close()
        print("Server stopped. All timers cancelled.")


if __name__ == "__main__":
    run_server()
