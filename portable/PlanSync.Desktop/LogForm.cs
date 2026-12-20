using System;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;

namespace PlanSync.Desktop
{
    /// <summary>Revit > Activity log: what the bridge saw (connections, pairing, views created and deleted).</summary>
    internal sealed class LogForm : Form
    {
        private readonly TextBox _box = new TextBox
        {
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Both,
            WordWrap = false,
            Dock = DockStyle.Fill,
            Font = new Font(FontFamily.GenericMonospace, 9f),
            BackColor = SystemColors.Window,
        };

        public LogForm(IEnumerable<string> history, Icon? icon)
        {
            Text = "活動紀錄 Activity log - PlanSync";
            if (icon != null) Icon = icon;
#if NETFRAMEWORK
            Font = SystemFonts.MessageBoxFont;
#endif
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.Manual;
            Size = new Size(760, 420);
            MinimumSize = new Size(420, 240);
            ShowInTaskbar = false;

            var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, FlowDirection = FlowDirection.RightToLeft, AutoSize = true, Padding = new Padding(6) };
            var close = new Button { Text = "關閉 Close", AutoSize = true };
            close.Click += (_, __) => Close();
            var copy = new Button { Text = "複製 Copy", AutoSize = true };
            copy.Click += (_, __) => { if (_box.TextLength > 0) Clipboard.SetText(_box.Text); };
            buttons.Controls.Add(close);
            buttons.Controls.Add(copy);
            CancelButton = close;

            Controls.Add(_box);
            Controls.Add(buttons);
            _box.Text = string.Join(Environment.NewLine, history) + Environment.NewLine;
            _box.SelectionStart = _box.TextLength;
        }

        /// <summary>Adds a line; safe to call from any thread.</summary>
        public void Append(string line)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try { BeginInvoke((MethodInvoker)(() => { if (!IsDisposed) _box.AppendText(line + Environment.NewLine); })); }
            catch (InvalidOperationException) { /* closing */ }
        }
    }
}
