import Live
from typing import Tuple
from .handler import AbletonOSCHandler
import importlib
from . import browser as _browser_module

class ApplicationHandler(AbletonOSCHandler):
    def init_api(self):
        #--------------------------------------------------------------------------------
        # Hot-reload bootstrap: manager.py itself cannot be hot-reloaded, so a running Live
        # whose Manager predates BrowserHandler would never register it. In that case
        # reload and register it from here. A current manager.py (which names BrowserHandler in
        # init_api) registers it itself, so this is skipped.
        #--------------------------------------------------------------------------------
        try:
            manager_init_api = type(self.manager).init_api
            if "BrowserHandler" not in manager_init_api.__code__.co_names:
                # The old manager's reload_imports does not reload browser.py either.
                importlib.reload(_browser_module)
                self.manager._browser_bootstrap = _browser_module.BrowserHandler(self.manager)
        except Exception as e:
            self.logger.error("AbletonOSC: browser bootstrap failed: %s" % e)

        #--------------------------------------------------------------------------------
        # Generic callbacks
        #--------------------------------------------------------------------------------
        def get_version(_) -> Tuple:
            application = Live.Application.get_application()
            return application.get_major_version(), application.get_minor_version()
        self.osc_server.add_handler("/live/application/get/version", get_version)
        self.osc_server.send("/live/startup")

        def get_average_process_usage(_) -> Tuple:
            application = Live.Application.get_application()
            return application.average_process_usage,
        self.osc_server.add_handler("/live/application/get/average_process_usage", get_average_process_usage)
        self.osc_server.send("/live/application/get/average_process_usage")
