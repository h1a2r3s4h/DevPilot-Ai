import { useState, useEffect } from "react";
import { Sidebar } from "./components/Sidebar";
import { AskWorkspace } from "./components/AskWorkspace";
import { AgentWorkspace } from "./components/AgentWorkspace";
import { RepoManager } from "./components/RepoManager";
import { ObservabilityDashboard } from "./components/ObservabilityDashboard";
import { CommandPalette } from "./components/CommandPalette";
import { SettingsModal } from "./components/SettingsModal";
import { GitBranchPrModal } from "./components/GitBranchPrModal";
import { ToastProvider, useToast } from "./components/ui/Toast";
import { fetchRepos, fetchActiveRepo, switchRepo, type RepoRegistry } from "./utils/api";
import { Search, Settings, GitPullRequest, Menu } from "lucide-react";

function MainApp() {
  const [activeMode, setActiveMode] = useState<string>("ask");
  const [activeRepoName, setActiveRepoName] = useState<string>("");
  const [repos, setRepos] = useState<RepoRegistry>({});
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState<boolean>(false);

  // Modals state
  const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState<boolean>(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState<boolean>(false);
  const [isGitModalOpen, setIsGitModalOpen] = useState<boolean>(false);

  const { toast } = useToast();

  // Load repositories and active repo
  const refreshRepos = async () => {
    try {
      const [registry, active] = await Promise.all([
        fetchRepos().catch(() => ({})),
        fetchActiveRepo().catch(() => null),
      ]);
      setRepos(registry);
      if (active && active.name) {
        setActiveRepoName(active.name);
      } else {
        const repoNames = Object.keys(registry);
        if (repoNames.length > 0) {
          setActiveRepoName(repoNames[0]);
        } else {
          setActiveRepoName("No active repo");
        }
      }
    } catch (e) {
      console.warn("Failed to check active repos:", e);
      setActiveRepoName("Backend offline");
    }
  };

  useEffect(() => {
    document.documentElement.classList.add("dark");
    document.documentElement.classList.remove("light");
    refreshRepos();
  }, []);

  // Global Shortcuts (Cmd+K for Command Search)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Cmd/Ctrl + K: Command Palette
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setIsCommandPaletteOpen((prev) => !prev);
        return;
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const handleSwitchRepo = async (targetPath: string) => {
    try {
      await switchRepo(targetPath);
      toast({ type: "success", title: "Switched Repository", description: `Activated ${targetPath}` });
      await refreshRepos();
    } catch (err: any) {
      toast({ type: "error", title: "Failed to switch repo", description: err.message });
    }
  };

  const getModeTitle = () => {
    switch (activeMode) {
      case "ask":
        return "Code Intelligence";
      case "agent":
        return "Agent Pipelines";
      case "repos":
        return "Repositories";
      case "observability":
        return "Telemetry & Logs";
      default:
        return "Workspace";
    }
  };

  return (
    <div className="flex h-dvh w-screen bg-mesh-dark overflow-hidden text-zinc-100 font-sans antialiased dark select-none relative">
      {/* Collapsible Sidebar + Mobile Drawer */}
      <Sidebar
        activeMode={activeMode}
        setActiveMode={setActiveMode}
        isCollapsed={isSidebarCollapsed}
        setIsCollapsed={setIsSidebarCollapsed}
        onOpenSettings={() => setIsSettingsOpen(true)}
        isMobileOpen={isMobileMenuOpen}
        onCloseMobile={() => setIsMobileMenuOpen(false)}
      />

      {/* Main Content Area */}
      <main className="flex-1 flex flex-col min-w-0 overflow-hidden relative">
        {/* Minimal Studio Global Header */}
        <header className="flex items-center justify-between gap-2 px-3 sm:px-6 h-13 bg-zinc-950/90 backdrop-blur-md border-b border-zinc-900 z-20 select-none shrink-0">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <button
              onClick={() => setIsMobileMenuOpen(true)}
              className="md:hidden p-1.5 -ml-1 text-zinc-400 hover:text-zinc-100 rounded-lg hover:bg-zinc-900 transition-colors duration-150 shrink-0"
              aria-label="Open navigation menu"
              title="Menu"
            >
              <Menu size={18} />
            </button>

            <span className="font-heading text-xs sm:text-sm font-semibold text-zinc-200 tracking-tight truncate">
              {getModeTitle()}
            </span>
          </div>

          {/* Right Header Actions */}
          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            <button
              onClick={() => setIsCommandPaletteOpen(true)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-zinc-900/70 hover:bg-zinc-900 border border-zinc-800/80 hover:border-zinc-700 text-xs text-zinc-400 hover:text-zinc-200 transition-all duration-150 font-mono"
              title="Open Command Palette (⌘K)"
            >
              <Search size={13} className="text-zinc-500" />
              <span className="hidden sm:inline">Search</span>
              <kbd className="hidden sm:inline px-1.5 py-0.5 text-[9px] bg-zinc-950 border border-zinc-800 rounded text-zinc-400">
                ⌘K
              </kbd>
            </button>

            <button
              onClick={() => setIsGitModalOpen(true)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-zinc-900/70 hover:bg-zinc-900 border border-zinc-800/80 hover:border-zinc-700 text-xs font-mono text-zinc-300 hover:text-cyan-300 transition-all duration-150"
              title="Git Branch & Pull Request"
            >
              <GitPullRequest size={13} className="text-cyan-400" />
              <span className="hidden sm:inline">Branch & PR</span>
            </button>

            <button
              onClick={() => setIsSettingsOpen(true)}
              className="p-1.5 text-zinc-500 hover:text-zinc-200 rounded-lg hover:bg-zinc-900 transition-colors duration-150"
              title="Platform Settings"
            >
              <Settings size={15} />
            </button>
          </div>
        </header>

        {/* Content routing based on mode with smooth animation */}
        <div key={activeMode} className="flex-1 overflow-hidden flex flex-col relative z-10 animate-fade-in">
          {activeMode === "ask" ? (
            <AskWorkspace
              activeRepoName={activeRepoName}
              repos={repos}
              onSwitchRepo={handleSwitchRepo}
            />
          ) : activeMode === "agent" ? (
            <AgentWorkspace activeRepoName={activeRepoName} />
          ) : activeMode === "repos" ? (
            <RepoManager onRepoUpdated={refreshRepos} />
          ) : (
            <ObservabilityDashboard />
          )}
        </div>
      </main>

      {/* Global Command Palette */}
      <CommandPalette
        isOpen={isCommandPaletteOpen}
        onClose={() => setIsCommandPaletteOpen(false)}
        setActiveMode={setActiveMode}
        repos={repos}
        onSwitchRepo={handleSwitchRepo}
        onNewChat={() => {
          setActiveMode("ask");
        }}
        onOpenSettings={() => setIsSettingsOpen(true)}
        onOpenGitModal={() => setIsGitModalOpen(true)}
      />

      {/* Global Settings Modal */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        activeRepo={activeRepoName}
      />

      {/* Global Git Branch & PR Automation Modal */}
      <GitBranchPrModal
        isOpen={isGitModalOpen}
        onClose={() => setIsGitModalOpen(false)}
      />
    </div>
  );
}

function App() {
  return (
    <ToastProvider>
      <MainApp />
    </ToastProvider>
  );
}

export default App;
