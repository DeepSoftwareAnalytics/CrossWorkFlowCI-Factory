"""Read workflow YAML without implicit conversions of keys like on."""
import yaml


def load_workflow(source):
    loader = getattr(yaml, "CBaseLoader", None)
    if loader:
        try:
            return yaml.load(source, Loader=loader)
        except yaml.YAMLError:
            pass
    return yaml.load(source, Loader=yaml.BaseLoader)
