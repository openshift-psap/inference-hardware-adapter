"""Local operator decisions for the review CLI, never a cluster authorization grant."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .core import digest
from .documents import StaticBinding
from .inventory import InventoryError, inspect_pool


class ApprovalStore:
    def __init__(self, kubeconfig: Path):
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        self.directory = config / "inference-hardware-adapter" / "approvals"
        # The revision additionally binds the selected node UIDs and NAD contents.
        self.context = digest(str(kubeconfig.resolve()))

    def path(self, binding):
        scope = [self.context, binding.site.project, binding.site.nodeType, binding.source.recipe]
        return self.directory / (digest(scope).removeprefix("sha256:") + ".json")

    @staticmethod
    def _read(path):
        try:
            info = path.lstat()
            if (
                path.is_symlink()
                or not path.is_file()
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
            ):
                raise InventoryError("unsafe_local_approval")
            record = json.loads(path.read_text())
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise InventoryError("unreadable_local_approval") from exc
        if not isinstance(record, dict):
            raise InventoryError("invalid_local_approval")
        return record

    def read(self, binding):
        record = self._read(self.path(binding))
        if record is None:
            return None
        if (
            record.get("state") not in ("approved", "revoked")
            or not isinstance(record.get("revision"), str)
            or record.get("project") != binding.site.project
            or record.get("nodeType") != binding.site.nodeType
            or record.get("recipe") != binding.source.recipe
        ):
            raise InventoryError("invalid_local_approval")
        return record

    def write(self, binding, revision, state):
        record = {
            "project": binding.site.project,
            "nodeType": binding.site.nodeType,
            "recipe": binding.source.recipe,
            "revision": revision,
            "state": state,
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        }
        return self._write(self.path(binding), record)

    @staticmethod
    def _write(path, record):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
            try:
                json.dump(record, file, indent=2)
                file.write("\n")
                file.flush()
                os.replace(file.name, path)
            finally:
                Path(file.name).unlink(missing_ok=True)
        return record

    def _class_path(self, class_id):
        return self.directory / "classes" / (digest([self.context, class_id])[7:] + ".json")

    def read_class(self, class_id):
        record = self._read(self._class_path(class_id))
        if record is None:
            return None
        if (
            record.get("state") not in ("approved", "revoked")
            or record.get("classId") != class_id
            or record.get("context") != self.context
            or not isinstance(record.get("revision"), str)
            or not isinstance(record.get("formFactor"), str)
            or not isinstance(record.get("updatedAt"), str)
            or record.get("decisionId")
            != digest({k: v for k, v in record.items() if k != "decisionId"})
        ):
            raise InventoryError("invalid_class_approval")
        return record

    def _save_class(self, class_id, revision, form_factor, state):
        record = dict(
            context=self.context,
            classId=class_id,
            revision=revision,
            formFactor=form_factor,
            state=state,
            updatedAt=datetime.now(timezone.utc).isoformat(),
            operatorUid=os.getuid(),
        )
        record["decisionId"] = digest(record)
        return self._write(self._class_path(class_id), record)

    def revisions(self, profile, transient):
        record = self.read(StaticBinding.model_validate(profile))
        if record is None:
            return transient
        # Old launch flags must not bypass a newer local decision.
        return [record["revision"]] if record["state"] == "approved" else []


def review(reader, store, profile, expected=None):
    binding = StaticBinding.model_validate(profile)
    observation = inspect_pool(reader, profile)
    summary = observation.summary(binding)
    print(
        json.dumps(
            {"source": profile["source"], "site": profile["site"], "candidate": summary}, indent=2
        )
    )
    if any(issue["severity"] == "error" for issue in summary["issues"]):
        raise InventoryError("binding_has_blockers")
    if expected is None:
        try:
            answer = input("Approve this exact binding for local review? [y/N] ")
        except EOFError:
            return None
        if answer.strip().lower() not in ("yes", "y"):
            return None
        # Re-read after interactive review; never approve a moving target.
        expected = observation.revision
        observation = inspect_pool(reader, profile)
    if expected != observation.revision:
        raise InventoryError("revision_changed")
    return store.write(binding, expected, "approved")
