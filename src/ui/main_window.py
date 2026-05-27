"""
Main Window — PyQt6 interface for SwiftClip Agent.

Layout:
┌──────────────────────────────────────┐
│ Mode selector + Status               │
├──────────────────────────────────────┤
│ Input bar                            │
├──────────────────┬───────────────────┤
│ Chromium view    │ Thinking panel    │
│                  │                   │
├──────────────────┴───────────────────┤
│ Status bar + Server info             │
└──────────────────────────────────────┘
"""

import asyncio
import logging

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QLabel, QTextEdit, QComboBox,
    QProgressBar, QSplitter, QStatusBar
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize
from PyQt6.QtGui import QFont, QKeyEvent

logger = logging.getLogger("swiftclip.ui")


class AgentWorker(QThread):
    """Worker thread for agent loop (non-blocking UI)."""
    thinking = pyqtSignal(str)
    action = pyqtSignal(str)
    result = pyqtSignal(str)
    error = pyqtSignal(str)
    finished_signal = pyqtSignal(str)

    def __init__(self, agent, objective: str):
        super().__init__()
        self.agent = agent
        self.objective = objective

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            self.agent.on_thinking = lambda t: self.thinking.emit(t)
            self.agent.on_action = lambda a: self.action.emit(a)
            self.agent.on_result = lambda r: self.result.emit(r)
            self.agent.on_error = lambda e: self.error.emit(e)
            result = loop.run_until_complete(self.agent.run(self.objective))
            self.finished_signal.emit(result)
        except Exception as e:
            self.error.emit(str(e))
        finally:
            loop.close()


class MainWindow(QMainWindow):
    """Main application window."""

    def __init__(self, agent_core, engine, config: dict):
        super().__init__()
        self.agent = agent_core
        self.engine = engine
        self.config = config
        self.worker = None

        self.setWindowTitle("SwiftClip Agent")
        self.setMinimumSize(QSize(1100, 700))
        self._setup_ui()
        self._setup_style()

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # ── Top bar: Mode + Status ──
        top_bar = QHBoxLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["🏠 Mode Local", "🌐 Serveur MCP"])
        self.mode_combo.setFixedWidth(180)
        top_bar.addWidget(self.mode_combo)

        self.status_label = QLabel("● Prêt")
        self.status_label.setStyleSheet("color: #4ade80; font-weight: bold;")
        top_bar.addWidget(self.status_label)
        top_bar.addStretch()

        self.iter_label = QLabel("Itération 0/20")
        self.iter_label.setStyleSheet("color: #94a3b8;")
        top_bar.addWidget(self.iter_label)

        self.mode_label = QLabel("🧠 Gemma 4 Local")
        self.mode_label.setStyleSheet("color: #94a3b8;")
        top_bar.addWidget(self.mode_label)

        layout.addLayout(top_bar)

        # ── Input bar ──
        input_bar = QHBoxLayout()
        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("💬 Décrivez votre tâche...")
        self.input_field.setFont(QFont("Segoe UI", 12))
        self.input_field.returnPressed.connect(self._on_submit)
        input_bar.addWidget(self.input_field)

        self.btn_submit = QPushButton("▶")
        self.btn_submit.setFixedSize(40, 40)
        self.btn_submit.clicked.connect(self._on_submit)
        self.btn_submit.setStyleSheet("background: #3b82f6; color: white; font-size: 18px; border-radius: 8px;")
        input_bar.addWidget(self.btn_submit)

        self.btn_stop = QPushButton("⏹")
        self.btn_stop.setFixedSize(40, 40)
        self.btn_stop.clicked.connect(self._on_stop)
        self.btn_stop.setStyleSheet("background: #ef4444; color: white; font-size: 18px; border-radius: 8px;")
        self.btn_stop.setEnabled(False)
        input_bar.addWidget(self.btn_stop)

        layout.addLayout(input_bar)

        # ── Main content: Chromium placeholder + Thinking panel ──
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Browser view (placeholder until embedded)
        self.browser_view = QTextEdit()
        self.browser_view.setReadOnly(True)
        self.browser_view.setPlaceholderText("🌐 Vue navigateur Chromium\n\n(Le navigateur s'ouvrira dans une fenêtre séparée)")
        self.browser_view.setFont(QFont("Consolas", 10))
        splitter.addWidget(self.browser_view)

        # Right: Thinking + Actions panel
        right_panel = QVBoxLayout()
        thinking_label = QLabel("🧠 Raisonnement")
        thinking_label.setStyleSheet("color: #a78bfa; font-weight: bold; font-size: 13px;")
        right_panel.addWidget(thinking_label)

        self.thinking_view = QTextEdit()
        self.thinking_view.setReadOnly(True)
        self.thinking_view.setFont(QFont("Consolas", 10))
        self.thinking_view.setStyleSheet("background: #1e1b2e; color: #c4b5fd; border: 1px solid #3b2d6b;")
        right_panel.addWidget(self.thinking_view)

        action_label = QLabel("⚡ Actions")
        action_label.setStyleSheet("color: #38bdf8; font-weight: bold; font-size: 13px;")
        right_panel.addWidget(action_label)

        self.action_view = QTextEdit()
        self.action_view.setReadOnly(True)
        self.action_view.setMaximumHeight(150)
        self.action_view.setFont(QFont("Consolas", 10))
        self.action_view.setStyleSheet("background: #0c1929; color: #7dd3fc; border: 1px solid #1e3a5f;")
        right_panel.addWidget(self.action_view)

        right_widget = QWidget()
        right_widget.setLayout(right_panel)
        splitter.addWidget(right_widget)

        splitter.setSizes([700, 380])
        layout.addWidget(splitter, stretch=1)

        # ── Bottom: Server bar ──
        self.server_label = QLabel("🌐 Serveur MCP : désactivé")
        self.server_label.setStyleSheet("color: #64748b; padding: 4px;")
        layout.addWidget(self.server_label)

        # ── Progress ──
        self.progress = QProgressBar()
        self.progress.setMaximum(self.config.get("agent", {}).get("max_iterations", 20))
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        layout.addWidget(self.progress)

    def _setup_style(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #0f0f1a; color: #e2e8f0; }
            QLineEdit { 
                background: #1e1e2e; border: 1px solid #334155; 
                border-radius: 8px; padding: 8px 12px; color: #e2e8f0;
            }
            QLineEdit:focus { border: 1px solid #3b82f6; }
            QTextEdit { border: 1px solid #1e293b; border-radius: 6px; }
            QComboBox { background: #1e1e2e; border: 1px solid #334155; border-radius: 6px; padding: 4px 8px; }
            QProgressBar { background: #1e1e2e; border: none; }
            QProgressBar::chunk { background: #3b82f6; border-radius: 2px; }
            QLabel { color: #e2e8f0; }
        """)

    def _on_submit(self):
        objective = self.input_field.text().strip()
        if not objective:
            return

        self.input_field.setEnabled(False)
        self.btn_submit.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.thinking_view.clear()
        self.action_view.clear()
        self.browser_view.clear()
        self.status_label.setText("● En cours...")
        self.status_label.setStyleSheet("color: #facc15; font-weight: bold;")

        self.worker = AgentWorker(self.agent, objective)
        self.worker.thinking.connect(self._on_thinking)
        self.worker.action.connect(self._on_action)
        self.worker.result.connect(self._on_result)
        self.worker.error.connect(self._on_error)
        self.worker.finished_signal.connect(self._on_finished)
        self.worker.start()

    def _on_stop(self):
        if self.agent:
            self.agent.stop()
        self.status_label.setText("● Arrêté")
        self.status_label.setStyleSheet("color: #ef4444; font-weight: bold;")
        self._reset_ui()

    def _on_thinking(self, text: str):
        self.thinking_view.append(text)
        self.thinking_view.verticalScrollBar().setValue(
            self.thinking_view.verticalScrollBar().maximum()
        )

    def _on_action(self, text: str):
        self.action_view.append(f"→ {text}")
        self.action_view.verticalScrollBar().setValue(
            self.action_view.verticalScrollBar().maximum()
        )
        # Update iteration
        self.iter_label.setText(f"Itération {self.agent.iteration}/{self.agent.max_iterations}")
        self.progress.setValue(self.agent.iteration)

    def _on_result(self, text: str):
        self.browser_view.append(f"✅ {text}")

    def _on_error(self, text: str):
        self.action_view.append(f"❌ {text}")

    def _on_finished(self, result: str):
        self.browser_view.append(f"\n═══ Résultat final ═══\n{result}")
        self.status_label.setText("● Terminé")
        self.status_label.setStyleSheet("color: #4ade80; font-weight: bold;")
        self._reset_ui()

    def _reset_ui(self):
        self.input_field.setEnabled(True)
        self.input_field.clear()
        self.btn_submit.setEnabled(True)
        self.btn_stop.setEnabled(False)
