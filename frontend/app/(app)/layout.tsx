import { RequireAuth } from "../../components/auth/RequireAuth";
import { AppShell } from "../../components/AppShell";
import { WorkspaceProvider } from "../../components/workspace/WorkspaceContext";

export default function AppLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <WorkspaceProvider>
      <RequireAuth>
        <AppShell>{children}</AppShell>
      </RequireAuth>
    </WorkspaceProvider>
  );
}
