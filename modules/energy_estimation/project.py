from pathlib import Path


class Project:

    def __init__(self, project_path: str):

        self.project_path = Path(project_path)

        if not self.project_path.exists():
            raise FileNotFoundError(
                f"Project not found: {project_path}"
            )

        if not self.project_path.is_dir():
            raise ValueError(
                "Project path must be a directory"
            )

        self._file_count = None

    def get_files(self):

        return [
            file
            for file in self.project_path.rglob("*")
            if file.is_file()
        ]

    def get_file_count(self):
        # Project metadata is attached to every live measurement snapshot.
        # Cache it so a long-running measurement does not recursively walk
        # the entire project again for each SSE event.
        if self._file_count is None:
            self._file_count = len(self.get_files())
        return self._file_count
