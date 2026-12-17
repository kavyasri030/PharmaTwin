import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/realtime_sync_service.dart';
import '../../../../core/providers/auth_provider.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../shared/widgets/glass_card.dart';
import '../../../../shared/widgets/particle_background.dart';

class AdminScreen extends ConsumerStatefulWidget {
  const AdminScreen({super.key});

  @override
  ConsumerState<AdminScreen> createState() => _AdminScreenState();
}

class _AdminScreenState extends ConsumerState<AdminScreen> {
  Map<String, dynamic> _stats = {};
  bool _isRetraining = false;
  StreamSubscription<Map<String, dynamic>>? _syncSub;

  @override
  void initState() {
    super.initState();
    _loadStats();
    _syncSub = ref.read(realtimeSyncProvider.notifier).events.listen((event) {
      if (mounted) _loadStats();
    });
  }

  @override
  void dispose() {
    _syncSub?.cancel();
    super.dispose();
  }

  Future<void> _loadStats() async {
    try {
      final resp = await ref.read(apiClientProvider).get('/admin/stats');
      if (resp.data is Map && mounted) {
        setState(() {
          _stats = Map<String, dynamic>.from(resp.data as Map);
        });
      }
    } catch (_) {}
  }

  Future<void> _retrainAll() async {
    setState(() => _isRetraining = true);
    try {
      await ref.read(apiClientProvider).post('/admin/ai/retrain');
      await _loadStats();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Llama 3 & AI Ensemble calibrated across Web + App'),
            backgroundColor: AppTheme.neonGreen,
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Retrain failed: $e'),
            backgroundColor: AppTheme.neonRed,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isRetraining = false);
    }
  }

  Future<void> _showServerConfigDialog() async {
    final client = ref.read(apiClientProvider);
    final controller = TextEditingController(text: client.activeBaseUrl);
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.bgCard,
        title: const Text('BACKEND SERVER URL',
            style: TextStyle(
                fontFamily: 'Orbitron',
                fontSize: 13,
                color: AppTheme.neonCyan)),
        content: TextField(
          controller: controller,
          style: const TextStyle(
              fontFamily: 'SpaceMono', fontSize: 12, color: Colors.white),
          decoration: const InputDecoration(
            hintText: 'http://192.168.1.10:8000/api/v1',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('CANCEL'),
          ),
          ElevatedButton(
            onPressed: () async {
              await client.setCustomBaseUrl(controller.text);
              await ref.read(realtimeSyncProvider.notifier).reconnect();
              await _loadStats();
              if (ctx.mounted) Navigator.pop(ctx);
            },
            child: const Text('SAVE & SYNC'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final syncState = ref.watch(realtimeSyncProvider);
    final llamaInfo = _stats['llama_status'] is Map
        ? Map<String, dynamic>.from(_stats['llama_status'] as Map)
        : syncState.llamaStatus;
    final llamaOnline = llamaInfo['available'] == true;
    final dbMode = _stats['db_mode']?.toString() ?? syncState.dbMode;

    return Scaffold(
      backgroundColor: AppTheme.bgDeep,
      body: Stack(
        children: [
          const ParticleBackground(density: 10),
          SafeArea(
            child: CustomScrollView(
              slivers: [
                SliverToBoxAdapter(child: _buildHeader(context)),
                SliverToBoxAdapter(
                    child: _buildSystemStatus(
                        syncState, llamaOnline, dbMode)),
                SliverToBoxAdapter(child: _buildAiModels(llamaOnline)),
                SliverToBoxAdapter(child: _buildUserManagement()),
                SliverToBoxAdapter(child: _buildDangerZone(context)),
                const SliverPadding(padding: EdgeInsets.only(bottom: 100)),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildHeader(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
      child: Row(
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'ADMIN PANEL',
                style: Theme.of(context).textTheme.headlineLarge?.copyWith(
                  foreground: Paint()
                    ..shader = const LinearGradient(
                      colors: [AppTheme.neonRed, AppTheme.neonPurple],
                    ).createShader(const Rect.fromLTWH(0, 0, 200, 30)),
                ),
              ),
              const Text('SYSTEM MANAGEMENT · REAL-TIME SYNC',
                  style: TextStyle(
                    fontFamily: 'SpaceMono',
                    fontSize: 9,
                    color: AppTheme.textMuted,
                    letterSpacing: 1.5,
                  )),
            ],
          ),
          const Spacer(),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(6),
              color: AppTheme.neonRed.withValues(alpha: 0.1),
              border: Border.all(
                  color: AppTheme.neonRed.withValues(alpha: 0.4)),
            ),
            child: const Text('ADMIN',
                style: TextStyle(
                  fontFamily: 'Orbitron',
                  fontSize: 10,
                  color: AppTheme.neonRed,
                  letterSpacing: 1.5,
                )),
          ),
        ],
      ),
    ).animate().fadeIn().slideY(begin: -0.2);
  }

  Widget _buildSystemStatus(
      SyncState syncState, bool llamaOnline, String dbMode) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: GlassCard(
        borderColor: AppTheme.neonGreen.withValues(alpha: 0.3),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Row(
              children: [
                Icon(Icons.monitor_heart_outlined,
                    color: AppTheme.neonGreen, size: 16),
                SizedBox(width: 8),
                Text('SYSTEM STATUS',
                    style: TextStyle(
                      fontFamily: 'Orbitron',
                      fontSize: 12,
                      color: AppTheme.neonGreen,
                      letterSpacing: 1.5,
                    )),
              ],
            ),
            const SizedBox(height: 16),
            _StatusRow(
                'Llama 3 (Ollama)',
                llamaOnline ? 'ONLINE' : 'STANDBY',
                llamaOnline ? AppTheme.neonGreen : AppTheme.neonYellow),
            _StatusRow(
                'Database',
                dbMode == 'mongodb' ? 'MONGODB ATLAS' : 'LOCAL SYNC DB',
                AppTheme.neonGreen),
            _StatusRow(
                'WebSocket Sync',
                syncState.isConnected
                    ? 'LIVE (${syncState.clients['total'] ?? 1})'
                    : 'RECONNECTING',
                syncState.isConnected ? AppTheme.neonCyan : AppTheme.neonOrange),
            const _StatusRow(
                'ML Ensemble', 'ALL 5 LOADED', AppTheme.neonCyan),
          ],
        ),
      ),
    ).animate().fadeIn(delay: 100.ms);
  }

  Widget _buildAiModels(bool llamaOnline) {
    final models = [
      (
        'Llama 3',
        llamaOnline ? 'Ollama LLM Reasoning (Online)' : 'Ollama LLM (Standby)',
        llamaOnline ? 'Active' : 'Standby',
        AppTheme.neonPurple
      ),
      ('LSTM', 'Stability Forecasting', 'Active', AppTheme.neonCyan),
      ('XGBoost', 'Degradation Prediction', 'Active', AppTheme.neonBlue),
      ('Bayesian NN', 'Uncertainty Quantification', 'Active', AppTheme.neonPurple),
      ('GRU', 'Time-Series Forecasting', 'Active', AppTheme.neonGreen),
    ];

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      child: GlassCard(
        borderColor: AppTheme.neonBlue.withValues(alpha: 0.3),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Row(
                  children: [
                    Icon(Icons.psychology_outlined,
                        color: AppTheme.neonBlue, size: 16),
                    SizedBox(width: 8),
                    Text('AI MODELS',
                        style: TextStyle(
                          fontFamily: 'Orbitron',
                          fontSize: 12,
                          color: AppTheme.neonBlue,
                          letterSpacing: 1.5,
                        )),
                  ],
                ),
                TextButton(
                  onPressed: _isRetraining ? null : _retrainAll,
                  child: Text(_isRetraining ? 'CALIBRATING...' : 'RETRAIN ALL',
                      style: const TextStyle(
                        fontFamily: 'Orbitron',
                        fontSize: 10,
                        color: AppTheme.neonRed,
                        letterSpacing: 1,
                      )),
                ),
              ],
            ),
            const SizedBox(height: 12),
            ...models.map((m) => _ModelRow(
                  name: m.$1,
                  purpose: m.$2,
                  status: m.$3,
                  color: m.$4,
                )),
          ],
        ),
      ),
    ).animate().fadeIn(delay: 200.ms);
  }

  Widget _buildUserManagement() {
    final users = '${_stats['total_users'] ?? 0}';
    final preds = '${_stats['total_predictions'] ?? 0}';
    final batches = '${_stats['total_batches'] ?? 0}';
    final reports = '${_stats['total_reports'] ?? 0}';

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      child: GlassCard(
        borderColor: AppTheme.neonCyan.withValues(alpha: 0.2),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Row(
              children: [
                Icon(Icons.people_outline,
                    color: AppTheme.neonCyan, size: 16),
                SizedBox(width: 8),
                Text('WORKSPACE TELEMETRY',
                    style: TextStyle(
                      fontFamily: 'Orbitron',
                      fontSize: 12,
                      color: AppTheme.neonCyan,
                      letterSpacing: 1.5,
                    )),
              ],
            ),
            const SizedBox(height: 16),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _StatBlock(users, 'USERS', AppTheme.neonCyan),
                _StatBlock(preds, 'PREDICTIONS', AppTheme.neonGreen),
                _StatBlock(batches, 'BATCHES', AppTheme.neonBlue),
                _StatBlock(reports, 'REPORTS', AppTheme.neonYellow),
              ],
            ),
          ],
        ),
      ),
    ).animate().fadeIn(delay: 300.ms);
  }

  Widget _buildDangerZone(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      child: GlassCard(
        borderColor: AppTheme.neonRed.withValues(alpha: 0.3),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Row(
              children: [
                Icon(Icons.warning_outlined,
                    color: AppTheme.neonRed, size: 16),
                SizedBox(width: 8),
                Text('SYSTEM ACTIONS',
                    style: TextStyle(
                      fontFamily: 'Orbitron',
                      fontSize: 12,
                      color: AppTheme.neonRed,
                      letterSpacing: 1.5,
                    )),
              ],
            ),
            const SizedBox(height: 16),
            _ActionButton(
              label: 'CONFIGURE BACKEND URL',
              icon: Icons.dns_outlined,
              color: AppTheme.neonCyan,
              onTap: _showServerConfigDialog,
            ),
            const SizedBox(height: 8),
            _ActionButton(
              label: 'RECONNECT LIVE SYNC',
              icon: Icons.sync,
              color: AppTheme.neonGreen,
              onTap: () => ref.read(realtimeSyncProvider.notifier).reconnect(),
            ),
            const SizedBox(height: 8),
            _ActionButton(
              label: 'SIGN OUT',
              icon: Icons.logout,
              color: AppTheme.neonRed,
              onTap: () async {
                final auth = ref.read(authServiceProvider);
                await auth.signOut();
              },
            ),
          ],
        ),
      ),
    ).animate().fadeIn(delay: 400.ms);
  }
}

class _StatusRow extends StatelessWidget {
  final String label, status;
  final Color color;

  const _StatusRow(this.label, this.status, this.color);

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        children: [
          Container(
            width: 7,
            height: 7,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color,
              boxShadow: [
                BoxShadow(
                    color: color.withValues(alpha: 0.5), blurRadius: 4)
              ],
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(label,
                style: const TextStyle(
                  fontFamily: 'SpaceMono',
                  fontSize: 12,
                  color: AppTheme.textSecondary,
                )),
          ),
          Text(status,
              style: TextStyle(
                fontFamily: 'Orbitron',
                fontSize: 10,
                color: color,
                letterSpacing: 0.8,
              )),
        ],
      ),
    );
  }
}

class _ModelRow extends StatelessWidget {
  final String name, purpose, status;
  final Color color;

  const _ModelRow({
    required this.name,
    required this.purpose,
    required this.status,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        children: [
          Container(
            width: 74,
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(4),
              color: color.withValues(alpha: 0.1),
              border: Border.all(color: color.withValues(alpha: 0.3)),
            ),
            child: Text(name,
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontFamily: 'Orbitron',
                  fontSize: 9,
                  color: color,
                  letterSpacing: 0.5,
                )),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(purpose,
                style: const TextStyle(
                  fontFamily: 'SpaceMono',
                  fontSize: 10,
                  color: AppTheme.textSecondary,
                )),
          ),
          Text(status.toUpperCase(),
              style: TextStyle(
                fontFamily: 'Orbitron',
                fontSize: 10,
                color: color,
                fontWeight: FontWeight.bold,
              )),
        ],
      ),
    );
  }
}

class _StatBlock extends StatelessWidget {
  final String value, label;
  final Color color;

  const _StatBlock(this.value, this.label, this.color);

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(value,
            style: TextStyle(
              fontFamily: 'Orbitron',
              fontSize: 22,
              color: color,
              fontWeight: FontWeight.w900,
            )),
        const SizedBox(height: 4),
        Text(label,
            textAlign: TextAlign.center,
            style: const TextStyle(
              fontFamily: 'SpaceMono',
              fontSize: 8,
              color: AppTheme.textMuted,
              letterSpacing: 0.8,
            )),
      ],
    );
  }
}

class _ActionButton extends StatelessWidget {
  final String label;
  final IconData icon;
  final Color color;
  final VoidCallback onTap;

  const _ActionButton({
    required this.label,
    required this.icon,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(10),
          color: color.withValues(alpha: 0.08),
          border: Border.all(color: color.withValues(alpha: 0.3)),
        ),
        child: Row(
          children: [
            Icon(icon, color: color, size: 18),
            const SizedBox(width: 12),
            Text(label,
                style: TextStyle(
                  fontFamily: 'Orbitron',
                  fontSize: 11,
                  color: color,
                  letterSpacing: 1,
                )),
            const Spacer(),
            Icon(Icons.chevron_right,
                color: color.withValues(alpha: 0.5), size: 18),
          ],
        ),
      ),
    );
  }
}
