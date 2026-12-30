"""
Flask application for managing the three Streamlit applications
"""

# Configure native OS certificates before importing Flask or any HTTP client.
from tls_bootstrap import install_system_certificate_store
SYSTEM_CERTIFICATE_STORE_ENABLED = install_system_certificate_store()

import os
import sys
import subprocess
import time
import json
import threading
from datetime import datetime
from queue import Queue, Empty
from flask import Flask, render_template, request, jsonify, Response
from flask_socketio import SocketIO, emit
import signal
import atexit
import requests
import logging
from pathlib import Path


try:
    from ReportEngine.flask_interface import report_bp, initialize_report_engine
    REPORT_ENGINE_AVAILABLE = True
except ImportError as e:
    print(f"Report Engine import failed: {e}")
    REPORT_ENGINE_AVAILABLE = False

from OpportunityEngine.flask_interface import create_opportunities_blueprint

app = Flask(__name__)
app.config['SECRET_KEY'] = 'Dedicated-to-creating-a-concise-and-versatile-public-opinion-analysis-platform'
socketio = SocketIO(app, cors_allowed_origins="*")


if REPORT_ENGINE_AVAILABLE:
    app.register_blueprint(report_bp, url_prefix='/api/report')
    print("Report Engine routes registered")
else:
    print("Report Engine unavailable; skipping route registration")

app.register_blueprint(create_opportunities_blueprint(), url_prefix="/api/opportunities")


os.environ['PYTHONIOENCODING'] = 'utf-8'
os.environ['PYTHONUTF8'] = '1'


LOG_DIR = Path('logs')
LOG_DIR.mkdir(exist_ok=True)


# SocialSourceBridge is hosted by the main BettaFish process. A bridge that was
# started separately is reused, but is never stopped by this application.
_social_bridge_runtime = None
_social_bridge_runtime_lock = threading.Lock()


def ensure_social_source_bridge():
    """Ensure the loopback SocialSourceBridge HTTP service is available."""
    global _social_bridge_runtime
    if os.getenv("BETTAFISH_SOCIAL_BRIDGE_AUTOSTART", "true").strip().lower() in {
        "0", "false", "no", "off"
    }:
        return {
            "ok": False,
            "status": "disabled",
            "error": "Automatic SocialSourceBridge startup is disabled by configuration.",
        }

    try:
        with _social_bridge_runtime_lock:
            if _social_bridge_runtime is None:
                from SocialSourceBridge.runtime import SocialSourceBridgeRuntime
                _social_bridge_runtime = SocialSourceBridgeRuntime()
        return _social_bridge_runtime.ensure_running()
    except Exception as exc:
        logging.getLogger(__name__).exception("SocialSourceBridge startup failed.")
        return {
            "ok": False,
            "status": "startup_error",
            "error": f"{type(exc).__name__}: {str(exc)[:240]}",
        }


def stop_social_source_bridge():
    """Stop the bridge only when this BettaFish process started it."""
    if _social_bridge_runtime is None:
        return {"ok": True, "status": "not_started"}
    try:
        return _social_bridge_runtime.stop()
    except Exception as exc:
        logging.getLogger(__name__).exception("SocialSourceBridge shutdown failed.")
        return {
            "ok": False,
            "status": "shutdown_error",
            "error": f"{type(exc).__name__}: {str(exc)[:240]}",
        }


def get_social_source_integration_status():
    """Check actual SearXNG !bang execution through the live bridge HTTP API."""
    bridge = ensure_social_source_bridge()
    if not bridge.get("ok"):
        return {
            "ok": False,
            "status": "bridge_unavailable",
            "bridge": bridge,
            "engines": {},
        }
    try:
        from config import SEARXNG_BASE_URL
        from SocialSourceBridge.integration import check_social_integrations

        result = check_social_integrations(
            searxng_base_url=SEARXNG_BASE_URL,
            bridge_base_url=bridge.get("url"),
        )
        result["bridge"] = bridge
        return result
    except Exception as exc:
        logging.getLogger(__name__).exception(
            "SocialSourceBridge/SearXNG integration check failed."
        )
        return {
            "ok": False,
            "status": "diagnostic_error",
            "bridge": bridge,
            "engines": {},
            "error": f"{type(exc).__name__}: {str(exc)[:240]}",
        }



def init_forum_log():
    """Initialize forum.log"""
    try:
        forum_log_file = LOG_DIR / "forum.log"

        if not forum_log_file.exists():
            with open(forum_log_file, 'w', encoding='utf-8') as f:
                start_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"=== ForumEngine initialization - {start_time} ===\n")
            print(f"ForumEngine: forum.log initialized")
        else:
            with open(forum_log_file, 'w', encoding='utf-8') as f:
                start_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                f.write(f"=== ForumEngine initialization - {start_time} ===\n")
            print(f"ForumEngine: forum.log initialized")
    except Exception as e:
        print(f"ForumEngine: failed to initialize forum.log: {e}")


init_forum_log()


def start_forum_engine():
    """Application helper."""
    try:
        from ForumEngine.monitor import start_forum_monitoring
        print("ForumEngine: starting forum...")
        success = start_forum_monitoring()
        if not success:
            print("ForumEngine: forum startup failed")
    except Exception as e:
        print(f"ForumEngine: failed to start forum: {e}")


def stop_forum_engine():
    """Application helper."""
    try:
        from ForumEngine.monitor import stop_forum_monitoring
        print("ForumEngine: stopping forum...")
        stop_forum_monitoring()
        print("ForumEngine: forum stopped")
    except Exception as e:
        print(f"ForumEngine: failed to stop forum: {e}")

def parse_forum_log_line(line):
    """Parse forum.log lines and extract dialogue."""
    import re
    

    pattern = r'\[(\d{2}:\d{2}:\d{2})\]\s*\[([A-Z]+)\]\s*(.*)'
    match = re.match(pattern, line)
    
    if match:
        timestamp, source, content = match.groups()
        

        if source == 'SYSTEM' or not content.strip():
            return None
        

        if source not in ['QUERY', 'INSIGHT', 'MEDIA']:
            return None
        

        message_type = 'agent'
        sender = f'{source} Engine'
        
        return {
            'type': message_type,
            'sender': sender,
            'content': content.strip(),
            'timestamp': timestamp,
            'source': source
        }
    
    return None


def monitor_forum_log():
    """Watch forum.log changes and push them to the frontend."""
    import time
    from pathlib import Path
    
    forum_log_file = LOG_DIR / "forum.log"
    last_position = 0
    processed_lines = set()  
    

    if forum_log_file.exists():
        with open(forum_log_file, 'r', encoding='utf-8', errors='ignore') as f:

            existing_lines = f.readlines()
            for line in existing_lines:
                line_hash = hash(line.strip())
                processed_lines.add(line_hash)
            last_position = f.tell()
    
    while True:
        try:
            if forum_log_file.exists():
                with open(forum_log_file, 'r', encoding='utf-8', errors='ignore') as f:
                    f.seek(last_position)
                    new_lines = f.readlines()
                    
                    if new_lines:
                        for line in new_lines:
                            line = line.rstrip('\n\r')
                            if line.strip():
                                line_hash = hash(line.strip())
                                

                                if line_hash in processed_lines:
                                    continue
                                
                                processed_lines.add(line_hash)
                                

                                parsed_message = parse_forum_log_line(line)
                                if parsed_message:
                                    socketio.emit('forum_message', parsed_message)
                                

                                timestamp = datetime.now().strftime('%H:%M:%S')
                                formatted_line = f"[{timestamp}] {line}"
                                socketio.emit('console_output', {
                                    'app': 'forum',
                                    'line': formatted_line
                                })
                        
                        last_position = f.tell()
                        

                        if len(processed_lines) > 1000:
                            processed_lines.clear()
            
            time.sleep(1)  
        except Exception as e:
            print(f"Forum log monitor error: {e}")
            time.sleep(5)


forum_monitor_thread = threading.Thread(target=monitor_forum_log, daemon=True)
forum_monitor_thread.start()


processes = {
    'insight': {'process': None, 'port': 8501, 'status': 'stopped', 'output': [], 'log_file': None},
    'media': {'process': None, 'port': 8502, 'status': 'stopped', 'output': [], 'log_file': None},
    'query': {'process': None, 'port': 8503, 'status': 'stopped', 'output': [], 'log_file': None},
    'forum': {'process': None, 'port': None, 'status': 'running', 'output': [], 'log_file': None}  
}


output_queues = {
    'insight': Queue(),
    'media': Queue(),
    'query': Queue(),
    'forum': Queue()
}

def write_log_to_file(app_name, line):
    """Write log entries to a file"""
    try:
        log_file_path = LOG_DIR / f"{app_name}.log"
        with open(log_file_path, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
            f.flush()
    except Exception as e:
        print(f"Error writing log for {app_name}: {e}")

def read_log_from_file(app_name, tail_lines=None):
    """Read log entries from a file"""
    try:
        log_file_path = LOG_DIR / f"{app_name}.log"
        if not log_file_path.exists():
            return []
        
        with open(log_file_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            lines = [line.rstrip('\n\r') for line in lines if line.strip()]
            
            if tail_lines:
                return lines[-tail_lines:]
            return lines
    except Exception as e:
        print(f"Error reading log for {app_name}: {e}")
        return []

def read_process_output(process, app_name):
    """Read process output and write it to a file"""
    import select
    import sys
    
    while True:
        try:
            if process.poll() is not None:

                remaining_output = process.stdout.read()
                if remaining_output:
                    lines = remaining_output.decode('utf-8', errors='replace').split('\n')
                    for line in lines:
                        line = line.strip()
                        if line:
                            timestamp = datetime.now().strftime('%H:%M:%S')
                            formatted_line = f"[{timestamp}] {line}"
                            write_log_to_file(app_name, formatted_line)
                            socketio.emit('console_output', {
                                'app': app_name,
                                'line': formatted_line
                            })
                break
            

            if sys.platform == 'win32':

                output = process.stdout.readline()
                if output:
                    line = output.decode('utf-8', errors='replace').strip()
                    if line:
                        timestamp = datetime.now().strftime('%H:%M:%S')
                        formatted_line = f"[{timestamp}] {line}"
                        

                        write_log_to_file(app_name, formatted_line)
                        

                        socketio.emit('console_output', {
                            'app': app_name,
                            'line': formatted_line
                        })
                else:

                    time.sleep(0.1)
            else:

                ready, _, _ = select.select([process.stdout], [], [], 0.1)
                if ready:
                    output = process.stdout.readline()
                    if output:
                        line = output.decode('utf-8', errors='replace').strip()
                        if line:
                            timestamp = datetime.now().strftime('%H:%M:%S')
                            formatted_line = f"[{timestamp}] {line}"
                            

                            write_log_to_file(app_name, formatted_line)
                            

                            socketio.emit('console_output', {
                                'app': app_name,
                                'line': formatted_line
                            })
                            
        except Exception as e:
            error_msg = f"Error reading output for {app_name}: {e}"
            print(error_msg)
            write_log_to_file(app_name, f"[{datetime.now().strftime('%H:%M:%S')}] {error_msg}")
            break

def start_streamlit_app(app_name, script_path, port):
    """Start the Streamlit application"""
    try:
        if processes[app_name]['process'] is not None:
            return False, "Application is already running"
        

        if not os.path.exists(script_path):
            return False, f"File does not exist: {script_path}"
        

        log_file_path = LOG_DIR / f"{app_name}.log"
        if log_file_path.exists():
            log_file_path.unlink()
        

        start_msg = f"[{datetime.now().strftime('%H:%M:%S')}] Starting {app_name} application..."
        write_log_to_file(app_name, start_msg)
        
        cmd = [
            sys.executable, '-m', 'streamlit', 'run',
            script_path,
            '--server.port', str(port),
            '--server.headless', 'true',
            '--browser.gatherUsageStats', 'false',

            '--logger.level', 'info',
            '--server.enableCORS', 'false'
        ]
        

        env = os.environ.copy()
        env.update({
            'PYTHONIOENCODING': 'utf-8',
            'PYTHONUTF8': '1',
            'LANG': 'en_US.UTF-8',
            'LC_ALL': 'en_US.UTF-8',
            'PYTHONUNBUFFERED': '1',  
            'STREAMLIT_BROWSER_GATHER_USAGE_STATS': 'false'
        })
        

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,  
            universal_newlines=False,
            cwd=os.getcwd(),
            env=env,
            encoding=None,  
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        )
        
        processes[app_name]['process'] = process
        processes[app_name]['status'] = 'starting'
        processes[app_name]['output'] = []
        

        output_thread = threading.Thread(
            target=read_process_output,
            args=(process, app_name),
            daemon=True
        )
        output_thread.start()
        
        return True, f"{app_name} application is starting..."
        
    except Exception as e:
        error_msg = f"Startup failed: {str(e)}"
        write_log_to_file(app_name, f"[{datetime.now().strftime('%H:%M:%S')}] {error_msg}")
        return False, error_msg

def stop_streamlit_app(app_name):
    """Stop the Streamlit application"""
    try:
        if processes[app_name]['process'] is None:
            return False, "Application is not running"
        
        process = processes[app_name]['process']
        process.terminate()
        

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        
        processes[app_name]['process'] = None
        processes[app_name]['status'] = 'stopped'
        
        return True, f"{app_name} Application stopped"
        
    except Exception as e:
        return False, f"Stop failed: {str(e)}"

def check_app_status():
    """Check application status"""
    for app_name, info in processes.items():
        if info['process'] is not None:
            if info['process'].poll() is None:

                try:
                    response = requests.get(f"http://localhost:{info['port']}", timeout=2)
                    if response.status_code == 200:
                        info['status'] = 'running'
                    else:
                        info['status'] = 'starting'
                except requests.exceptions.RequestException:
                    info['status'] = 'starting'
                except Exception:
                    info['status'] = 'starting'
            else:

                info['process'] = None
                info['status'] = 'stopped'

def wait_for_app_startup(app_name, max_wait_time=30):
    """Wait for the application to finish starting"""
    import time
    start_time = time.time()
    while time.time() - start_time < max_wait_time:
        info = processes[app_name]
        if info['process'] is None:
            return False, "Process has stopped"
        
        if info['process'].poll() is not None:
            return False, "Process failed to start"
        
        try:
            response = requests.get(f"http://localhost:{info['port']}", timeout=2)
            if response.status_code == 200:
                info['status'] = 'running'
                return True, "Started successfully"
        except:
            pass
        
        time.sleep(1)
    
    return False, "Startup timed out"

def cleanup_processes():
    """Clean up all application processes and the managed social bridge."""
    for app_name in processes:
        stop_streamlit_app(app_name)
    bridge_result = stop_social_source_bridge()
    if bridge_result.get("status") not in {"not_started", "already_stopped"}:
        print(f"SocialSourceBridge shutdown: {bridge_result.get('status')}")


atexit.register(cleanup_processes)

@app.route('/')
def index():
    """Application helper."""
    return render_template('index.html')

@app.route('/opportunities')
def opportunities_page():
    """Open the separate Job and Customer Opportunity Intelligence workspace."""
    return render_template('opportunities.html')

@app.route('/api/integrations/social-sources')
def social_source_integration_status():
    """Report whether SearXNG actually invokes both social bridge engines."""
    result = get_social_source_integration_status()
    return jsonify(result), (200 if result.get("ok") else 503)


@app.after_request
def log_opportunity_api_response(response):
    """Log response metadata without recording user query contents."""
    if request.path.startswith("/api/opportunities"):
        response_bytes = response.calculate_content_length()
        app.logger.info(
            "Opportunity API %s %s -> HTTP %s (Content-Type: %s, bytes: %s)",
            request.method,
            request.path,
            response.status_code,
            response.content_type or "unknown",
            response_bytes if response_bytes is not None else "streamed",
        )
        # These endpoints are dynamic and should never be served from a stale cache.
        response.headers["Cache-Control"] = "no-store"
    return response


@app.before_request
def ensure_bridge_for_opportunity_requests():
    """Ensure the optional bridge before a search is queued, not on every poll."""
    if request.path == "/api/opportunities/search" and request.method == "POST":
        result = ensure_social_source_bridge()
        if not result.get("ok"):
            app.logger.warning(
                "SocialSourceBridge is unavailable for Opportunity Engine requests: %s",
                result.get("error") or result.get("status"),
            )


@app.route('/api/status')
def get_status():
    """Get all application statuses"""
    check_app_status()
    return jsonify({
        app_name: {
            'status': info['status'],
            'port': info['port'],
            'output_lines': len(info['output'])
        }
        for app_name, info in processes.items()
    })

@app.route('/api/start/<app_name>')
def start_app(app_name):
    """Start the selected application"""
    if app_name not in processes:
        return jsonify({'success': False, 'message': 'Unknown application'})
    
    script_paths = {
        'insight': 'SingleEngineApp/insight_engine_streamlit_app.py',
        'media': 'SingleEngineApp/media_engine_streamlit_app.py',
        'query': 'SingleEngineApp/query_engine_streamlit_app.py'
    }
    
    success, message = start_streamlit_app(
        app_name, 
        script_paths[app_name], 
        processes[app_name]['port']
    )
    
    
    if success:

        startup_success, startup_message = wait_for_app_startup(app_name, 15)
        if not startup_success:
            message += f" but the startup health check failed: {startup_message}"
    
    return jsonify({'success': success, 'message': message})

@app.route('/api/stop/<app_name>')
def stop_app(app_name):
    """Stop the selected application"""
    if app_name not in processes:
        return jsonify({'success': False, 'message': 'Unknown application'})
    
    success, message = stop_streamlit_app(app_name)
    return jsonify({'success': success, 'message': message})

@app.route('/api/output/<app_name>')
def get_output(app_name):
    """Get application output"""
    if app_name not in processes:
        return jsonify({'success': False, 'message': 'Unknown application'})
    

    if app_name == 'forum':
        try:
            forum_log_content = read_log_from_file('forum')
            return jsonify({
                'success': True,
                'output': forum_log_content,
                'total_lines': len(forum_log_content)
            })
        except Exception as e:
            return jsonify({'success': False, 'message': f'Failed to read forum log: {str(e)}'})
    

    output_lines = read_log_from_file(app_name)
    
    return jsonify({
        'success': True,
        'output': output_lines
    })

@app.route('/api/test_log/<app_name>')
def test_log(app_name):
    """Test log writing"""
    if app_name not in processes:
        return jsonify({'success': False, 'message': 'Unknown application'})
    

    test_msg = f"[{datetime.now().strftime('%H:%M:%S')}] Test log message - {datetime.now()}"
    write_log_to_file(app_name, test_msg)
    

    socketio.emit('console_output', {
        'app': app_name,
        'line': test_msg
    })
    
    return jsonify({
        'success': True,
        'message': f'Test message written to {app_name} log'
    })

@app.route('/api/forum/start')
def start_forum_monitoring_api():
    """Manually start ForumEngine monitoring"""
    try:
        from ForumEngine.monitor import start_forum_monitoring
        success = start_forum_monitoring()
        if success:
            return jsonify({'success': True, 'message': 'ForumEngine forum started'})
        else:
            return jsonify({'success': False, 'message': 'ForumEngine forum failed to start'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'Failed to start forum: {str(e)}'})

@app.route('/api/forum/stop')
def stop_forum_monitoring_api():
    """Manually stop ForumEngine monitoring"""
    try:
        from ForumEngine.monitor import stop_forum_monitoring
        stop_forum_monitoring()
        return jsonify({'success': True, 'message': 'ForumEngine forum stopped'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'Failed to stop forum: {str(e)}'})

@app.route('/api/forum/log')
def get_forum_log():
    """Get the contents of the ForumEngine log"""
    try:
        forum_log_file = LOG_DIR / "forum.log"
        if not forum_log_file.exists():
            return jsonify({
                'success': True,
                'log_lines': [],
                'parsed_messages': [],
                'total_lines': 0
            })
        
        with open(forum_log_file, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
            lines = [line.rstrip('\n\r') for line in lines if line.strip()]
        
        # Parse each log line and extract dialogue information
        parsed_messages = []
        for line in lines:
            parsed_message = parse_forum_log_line(line)
            if parsed_message:
                parsed_messages.append(parsed_message)
        
        return jsonify({
            'success': True,
            'log_lines': lines,
            'parsed_messages': parsed_messages,
            'total_lines': len(lines)
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f'Failed to read forum.log: {str(e)}'})

@app.route('/api/search', methods=['POST'])
def search():
    """Unified search endpoint"""
    data = request.get_json()
    query = data.get('query', '').strip()
    
    if not query:
        return jsonify({'success': False, 'message': 'Search query cannot be empty'})
    


    

    check_app_status()
    running_apps = [name for name, info in processes.items() if info['status'] == 'running']
    
    if not running_apps:
        return jsonify({'success': False, 'message': 'No applications are running'})
    

    results = {}
    api_ports = {'insight': 8601, 'media': 8602, 'query': 8603}
    
    for app_name in running_apps:
        try:
            api_port = api_ports[app_name]

            response = requests.post(
                f"http://localhost:{api_port}/api/search",
                json={'query': query},
                timeout=10
            )
            if response.status_code == 200:
                results[app_name] = response.json()
            else:
                results[app_name] = {'success': False, 'message': 'API call failed'}
        except Exception as e:
            results[app_name] = {'success': False, 'message': str(e)}
    


    
    return jsonify({
        'success': True,
        'query': query,
        'results': results
    })

@socketio.on('connect')
def handle_connect():
    """Client connection"""
    emit('status', 'Connected to Flask server')

@socketio.on('request_status')
def handle_status_request():
    """Request a status update"""
    check_app_status()
    emit('status_update', {
        app_name: {
            'status': info['status'],
            'port': info['port']
        }
        for app_name, info in processes.items()
    })

if __name__ == '__main__':

    print("Starting SocialSourceBridge...")
    bridge_start = ensure_social_source_bridge()
    print(
        "SocialSourceBridge: "
        + ("available at " + str(bridge_start.get("url")) if bridge_start.get("ok")
           else "unavailable - " + str(bridge_start.get("error") or bridge_start.get("status")))
    )
    if bridge_start.get("ok"):
        print("Checking SearXNG Facebook and LinkedIn engine routes...")
        social_integration = get_social_source_integration_status()
        print("Social source integration: " + str(social_integration.get("status")))
        for provider, details in social_integration.get("engines", {}).items():
            print(
                f"  {provider}: {details.get('status')} "
                f"(SearXNG engine: {details.get('engine_name')}; "
                f"shortcut: {details.get('shortcut')}; "
                f"bridge request observed: {details.get('bridge_request_observed')})"
            )
            if details.get("error"):
                print(f"    detail: {details['error']}")

    print("Starting Streamlit applications...")
    

    print("Stopping ForumEngine monitoring to avoid file conflicts...")
    stop_forum_engine()
    
    script_paths = {
        'insight': 'SingleEngineApp/insight_engine_streamlit_app.py',
        'media': 'SingleEngineApp/media_engine_streamlit_app.py',
        'query': 'SingleEngineApp/query_engine_streamlit_app.py'
    }
    
    for app_name, script_path in script_paths.items():
        print(f"Checking file:  {script_path}")
        if os.path.exists(script_path):
            print(f"Starting {app_name}...")
            success, message = start_streamlit_app(app_name, script_path, processes[app_name]['port'])
            print(f"{app_name}: {message}")
            
            if success:
                print(f"Waiting for {app_name} to finish starting...")
                startup_success, startup_message = wait_for_app_startup(app_name, 30)
                print(f"{app_name} startup check: {startup_message}")
        else:
            print(f"Error: {script_path} does not exist")
    
    start_forum_engine()
    

    if REPORT_ENGINE_AVAILABLE:
        print("Initializing Report Engine...")
        if initialize_report_engine():
            print("Report Engine initialized successfully.")
            print("Report Engine baseline established; monitoring file changes.")
        else:
            print("Report Engine initialization failed.")
    
    print("Starting Flask server...")
    
    try:
        socketio.run(app, host='0.0.0.0', port=5000, debug=False)
    except KeyboardInterrupt:
        print("\nShutting down applications...")
    finally:
        cleanup_processes()

    
