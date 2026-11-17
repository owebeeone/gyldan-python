from pathlib import Path
import pytest
import gyldan
from gyldan_core import NotAllowed
from gyldan_testing import MemoryStorage


class Control:
    def __init__(self):
        self.calls = []

    def enable_logging(self, level):
        self.calls.append(("enable", level))
        return "logs/root.log"

    def enable_logging_in(self, directory, level):
        self.calls.append(("directory", directory, level))
        return str(Path(directory) / "root.log")

    def disable_logging(self):
        self.calls.append(("disable",))

    def set_log_level(self, level, category):
        self.calls.append(("level", level, category))


class Provider:
    def __init__(self):
        self.control = Control()

    def logging_control(self):
        return self.control


def test_facade_forwards_to_selected_plugin_without_owning_a_thread():
    provider = Provider()
    assert gyldan.enable_logging(provider, "debug") == Path("logs/root.log")
    assert gyldan.enable_logging_in(provider, Path("custom")) == Path("custom/root.log")
    gyldan.set_log_level(provider, "error", category="files")
    gyldan.disable_logging(provider)
    assert provider.control.calls == [("enable", "debug"), ("directory", "custom", "warning"),
                                      ("level", "error", "files"), ("disable",)]


def test_reference_memory_provider_is_not_given_native_logging():
    with pytest.raises(NotAllowed) as failure:
        gyldan.enable_logging(MemoryStorage())
    assert failure.value.reason == "logging_not_supported"
