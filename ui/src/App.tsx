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

  const getModeMeta = () => {
    switch (activeMode) {
      case "ask":
        return { badge: "INTELLIGENCE", subtitle: "SEMANTIC REPOSITORY GROUNDING" };
      case "agent":
        return { badge: "AGENTS", subtitle: "CLOSED-LOOP MULTI-AGENT PIPELINE" };
      case "repos":
        return { badge: "REPOSITORIES", subtitle: "SYNTAX TREE & EMBEDDING REGISTRY" };
      case "observability":
        return { badge: "TELEMETRY", subtitle: "METRICS, TRACES & GUARDRAIL AUDITS" };
      default:
        return { badge: "", subtitle: "" };
    }
  };

  const { badge, subtitle } = getModeMeta();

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
        {/* Glow Accent Ambient Background Lights */}
        <div className="absolute top-0 right-1/4 w-[480px] h-[320px] bg-gradient-to-br from-cyan-500/10 via-blue-600/5 to-transparent blur-3xl pointer-events-none z-0 animate-pulse-slow" />
        <div className="absolute bottom-10 left-1/4 w-[380px] h-[260px] bg-gradient-to-tr from-indigo-500/5 via-cyan-500/5 to-transparent blur-3xl pointer-events-none z-0" />

        {/* Global Sticky Header */}
        <header className="flex items-center justify-between gap-2 px-3 sm:px-6 lg:px-8 h-14 bg-zinc-950/80 backdrop-blur-xl border-b border-zinc-900/80 z-20 select-none shrink-0">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <button
              onClick={() => setIsMobileMenuOpen(true)}
              className="md:hidden p-2 -ml-1 text-zinc-400 hover:text-zinc-100 rounded-xl hover:bg-zinc-900 transition-colors shrink-0"
              aria-label="Open navigation menu"
              title="Menu"
            >
              <Menu size={18} />
            </button>

            <span className="font-heading text-sm font-black tracking-tight bg-gradient-to-r from-zinc-100 via-cyan-200 to-zinc-400 bg-clip-text text-transparent shrink-0">
              DevPilot
            </span>

            <div className="hidden xs:block w-[1px] h-3.5 bg-zinc-800 shrink-0" />

            {badge && (
              <span className="text-[9px] sm:text-[10px] font-bold bg-gradient-to-r from-cyan-500/20 to-blue-500/10 text-cyan-300 border border-cyan-500/30 px-2 sm:px-2.5 py-0.5 rounded-full tracking-wider shadow-xs shadow-cyan-500/10 truncate max-w-[110px] sm:max-w-none">
                {badge}
              </span>
            )}

            {subtitle && (
              <span className="text-[10px] text-zinc-500 font-mono tracking-wide hidden lg:inline truncate">
                {subtitle}
              </span>
            )}
          </div>

          {/* Right Header Navigation & Actions */}
          <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
            {/* Quick Command Palette Button */}
            <button
              onClick={() => setIsCommandPaletteOpen(true)}
              className="flex items-center gap-1.5 sm:gap-2 px-2.5 sm:px-3 py-1.5 rounded-xl bg-gradient-to-b from-zinc-900/80 to-zinc-950/80 hover:from-zinc-800/80 hover:to-zinc-900/80 border border-zinc-800/80 hover:border-cyan-500/30 text-xs text-zinc-400 hover:text-zinc-200 transition-all font-mono shadow-sm"
              title="Open Command Palette (⌘K)"
            >
              <Search size={13} className="text-zinc-500" />
              <span className="hidden sm:inline">Commands</span>
              <kbd className="hidden sm:inline px-1.5 py-0.5 text-[9px] bg-zinc-950 border border-zinc-800 rounded text-cyan-400 shadow-2xs font-semibold">
                ⌘K
              </kbd>
            </button>

            {/* Active Repo Pill */}
            {activeRepoName && (
              <div className="hidden lg:flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-gradient-to-r from-zinc-900/70 to-zinc-950/70 border border-zinc-800/80 text-[11px] font-mono text-zinc-300 shadow-2xs">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 shadow-sm shadow-emerald-400/50 animate-pulse" />
                <span className="text-zinc-500">Repo:</span>
                <span className="text-cyan-400 font-semibold truncate max-w-[140px]">{activeRepoName}</span>
              </div>
            )}

            {/* Git Branch & PR Automation Trigger */}
            <button
              onClick={() => setIsGitModalOpen(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-gradient-to-r from-cyan-950/40 to-zinc-900/80 hover:from-cyan-900/50 hover:to-zinc-800/80 border border-cyan-500/30 hover:border-cyan-400/60 text-xs font-mono text-cyan-300 transition-all shadow-sm"
              title="Open Git Branch & PR Automation"
            >
              <GitPullRequest size={13} className="text-cyan-400" />
              <span className="hidden sm:inline">Branch & PR</span>
            </button>

            {/* Quick Settings Trigger */}
            <button
              onClick={() => setIsSettingsOpen(true)}
              className="p-2 text-zinc-500 hover:text-zinc-300 rounded-xl hover:bg-zinc-900/80 transition-colors"
              title="Platform Settings"
            >
              <Settings size={16} />
            </button>
          </div>
        </header>

        {/* Cyberpunk Accent Gradient Line under Header */}
        <div className="h-[1px] w-full bg-gradient-to-r from-transparent via-cyan-500/40 to-transparent z-20 shrink-0" />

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
