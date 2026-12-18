"""Optional cloud context. Never export raw Node provider IDs."""

from typing import Literal
from urllib.parse import urlsplit

from .documents import Label, Record
from .inventory import InventoryError

CLUSTER_INFRA = "/apis/config.openshift.io/v1/infrastructures/cluster"
PROVIDERS = {
    "ibm": "ibmcloud",
    "ibmcloud": "ibmcloud",
    "aws": "aws",
    "azure": "azure",
    "gce": "gcp",
    "gcp": "gcp",
    "openstack": "openstack",
    "vsphere": "vsphere",
    "baremetal": "baremetal",
}


class Provider(Record):
    provider: Literal["ibmcloud", "aws", "azure", "gcp", "openstack", "vsphere", "baremetal"]


class Infrastructure(Provider):
    instanceType: Label | None = None
    virtualization: Literal["virtual-machine", "physical-host"] | None = None


def cluster_provider(reader):
    try:
        platform = reader.get(CLUSTER_INFRA)["status"]["platformStatus"]["type"]
        return PROVIDERS.get(platform.lower()), None
    except InventoryError as exc:
        return None, "forbidden" if str(exc) == "forbidden" else "unavailable"
    except (KeyError, AttributeError, TypeError):
        return None, "unknown"


def node_provider(node):
    raw = node.get("spec", {}).get("providerID")
    if not raw:
        return None
    try:
        parsed = urlsplit(raw)
    except (TypeError, ValueError, AttributeError):
        return "unknown"
    if not (parsed.netloc or parsed.path.strip("/")):
        return "unknown"
    return PROVIDERS.get(parsed.scheme, "unknown")


def describe_infrastructure(cluster, providers, shape):
    """Annotate only a unanimous provider; never split a schedulable class by hint."""
    platform, error = cluster
    known = providers - {None, "unknown"}
    evidence = {"sources": []}
    if error:
        evidence["platformLookup"] = error
    if platform:
        evidence["sources"].append("infrastructure.status.platformStatus.type")
    if known:
        evidence["sources"].append("node.spec.providerID")
    if len(known | ({platform} if platform else set())) > 1:
        return None, {**evidence, "status": "conflict"}
    if "unknown" in providers or (None in providers and not platform):
        return None, {**evidence, "status": "unknown"}
    provider = platform or next(iter(known), None)
    if not provider:
        return None, {**evidence, "status": "unknown"}
    scope = {"guest": "virtual-machine", "physical-host": "physical-host"}
    infra = Infrastructure(
        provider=provider,
        instanceType=shape["instanceType"],
        virtualization=scope.get(shape["scope"]),
    )
    return infra.model_dump(exclude_none=True), {**evidence, "status": "observed"}
