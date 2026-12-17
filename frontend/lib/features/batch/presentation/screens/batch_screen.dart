import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_animate/flutter_animate.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/realtime_sync_service.dart';
import '../../../../core/providers/auth_provider.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../shared/widgets/glass_card.dart';
import '../../../../shared/widgets/particle_background.dart';

class BatchScreen extends ConsumerStatefulWidget {
  const BatchScreen({super.key});

  @override
  ConsumerState<BatchScreen> createState() => _BatchScreenState();
}

class _BatchScreenState extends ConsumerState<BatchScreen> {
  final _searchController = TextEditingController();
  String _filterStatus = 'ALL';
  bool _isLoading = true;
  StreamSubscription<Map<String, dynamic>>? _syncSub;

  List<Map<String, dynamic>> _batches = [];

  @override
  void initState() {
    super.initState();
    _loadBatches();
    _syncSub = ref.read(realtimeSyncProvider.notifier).events.listen((event) {
      final type = event['type']?.toString() ?? '';
      if (type == 'batch_created' ||
          type == 'batch_updated' ||
          type == 'batch_deleted' ||
          type == 'sync_connected') {
        _loadBatches(silent: true);
      }
    });
  }

  @override
  void dispose() {
    _syncSub?.cancel();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _loadBatches({bool silent = false}) async {
    if (!silent && mounted) setState(() => _isLoading = true);
    try {
      final client = ref.read(apiClientProvider);
      final resp = await client.get('/batches/');
      if (resp.data is List && mounted) {
        final rows = List<dynamic>.from(resp.data as List);
        setState(() {
          _batches = rows.map((raw) {
            final b = Map<String, dynamic>.from(raw as Map);
            final created = b['created_at']?.toString() ?? '';
            return {
              'id': b['id']?.toString() ?? '',
              'batch_id': b['batch_id']?.toString() ?? '',
              'drug':
                  '${b['drug_name'] ?? 'Drug'} ${((b['strength_mg'] ?? 0) as num).round()}mg',
              'form': b['dosage_form']?.toString() ?? 'Tablet',
              'stability': ((b['stability_score'] ?? 0.85) as num).toDouble(),
              'risk': ((b['degradation_risk'] ?? 0.15) as num).toDouble(),
              'status': (b['status']?.toString() ?? 'ACTIVE').toUpperCase(),
              'date': created.length >= 10 ? created.substring(0, 10) : 'Today',
              'shelf_life':
                  ((b['predicted_shelf_life_months'] ?? 18.0) as num).toDouble(),
            };
          }).toList();
          _isLoading = false;
        });
        return;
      }
    } catch (_) {}

    if (mounted) {
      setState(() {
        _isLoading = false;
      });
    }
  }

  Future<void> _deleteBatch(String id) async {
    try {
      await ref.read(apiClientProvider).delete('/batches/$id');
      await _loadBatches(silent: true);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Delete failed: $e'),
            backgroundColor: AppTheme.neonRed,
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final filtered = _batches.where((b) {
      final term = _searchController.text.toLowerCase();
      final matchSearch = b['drug'].toString().toLowerCase().contains(term) ||
          b['batch_id'].toString().toLowerCase().contains(term);
      final matchStatus =
          _filterStatus == 'ALL' || b['status'] == _filterStatus;
      return matchSearch && matchStatus;
    }).toList();

    return Scaffold(
      backgroundColor: AppTheme.bgDeep,
      body: Stack(
        children: [
          const ParticleBackground(density: 15),
          SafeArea(
            child: Column(
              children: [
                // Header
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 16, 20, 8),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'BATCHES',
                            style: Theme.of(context)
                                .textTheme
                                .headlineLarge
                                ?.copyWith(
                              foreground: Paint()
                                ..shader = const LinearGradient(
                                  colors: [AppTheme.neonCyan, AppTheme.neonGreen],
                                ).createShader(const Rect.fromLTWH(0, 0, 200, 30)),
                            ),
                          ),
                          Text(
                            '${_batches.length} SYNCED PHARMACEUTICAL BATCHES',
                            style: const TextStyle(
                              fontFamily: 'SpaceMono',
                              fontSize: 10,
                              color: AppTheme.textMuted,
                              letterSpacing: 1.5,
                            ),
                          ),
                        ],
                      ),
                      FloatingActionButton.small(
                        onPressed: _showCreateBatchDialog,
                        backgroundColor: AppTheme.neonCyan,
                        foregroundColor: AppTheme.bgDeep,
                        child: const Icon(Icons.add),
                      ),
                    ],
                  ),
                ).animate().fadeIn().slideY(begin: -0.2),

                // Search
                Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                  child: Container(
                    decoration: AppTheme.glassDecoration(borderRadius: 12),
                    child: TextField(
                      controller: _searchController,
                      onChanged: (_) => setState(() {}),
                      style: const TextStyle(
                        fontFamily: 'SpaceMono',
                        fontSize: 13,
                        color: AppTheme.textPrimary,
                      ),
                      decoration: const InputDecoration(
                        hintText: 'Search batches...',
                        prefixIcon: Icon(Icons.search,
                            color: AppTheme.neonCyan, size: 20),
                        border: InputBorder.none,
                        contentPadding: EdgeInsets.symmetric(
                            horizontal: 16, vertical: 14),
                      ),
                    ),
                  ),
                ).animate().fadeIn(delay: 100.ms),

                // Status filters
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: Row(
                    children: [
                      'ALL',
                      'ACTIVE',
                      'REVIEW',
                      'PASSED',
                      'FAILED',
                    ]
                        .map((s) => _StatusFilter(
                              label: s,
                              isSelected: _filterStatus == s,
                              onTap: () => setState(() => _filterStatus = s),
                            ))
                        .toList(),
                  ),
                ).animate().fadeIn(delay: 150.ms),

                const SizedBox(height: 8),

                // Batch list
                Expanded(
                  child: _isLoading
                      ? const Center(
                          child: CircularProgressIndicator(
                              color: AppTheme.neonCyan),
                        )
                      : filtered.isEmpty
                          ? const Center(
                              child: Text(
                                'No batches yet. Tap + to create your first batch.',
                                style: TextStyle(
                                  fontFamily: 'SpaceMono',
                                  fontSize: 12,
                                  color: AppTheme.textMuted,
                                ),
                              ),
                            )
                          : RefreshIndicator(
                          onRefresh: () => _loadBatches(),
                          color: AppTheme.neonCyan,
                          child: ListView.builder(
                            padding: const EdgeInsets.symmetric(horizontal: 16),
                            itemCount: filtered.length,
                            itemBuilder: (context, index) {
                              final batch = filtered[index];
                              return _BatchCard(
                                batch: batch,
                                onDelete: () => _deleteBatch(
                                    batch['id'].toString().isNotEmpty
                                        ? batch['id'].toString()
                                        : batch['batch_id'].toString()),
                              )
                                  .animate()
                                  .fadeIn(
                                      delay: Duration(milliseconds: 60 * index))
                                  .slideX(begin: 0.05);
                            },
                          ),
                        ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  void _showCreateBatchDialog() {
    showModalBottomSheet(
      context: context,
      backgroundColor: AppTheme.bgCard,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
        side: BorderSide(color: AppTheme.borderGlass),
      ),
      builder: (ctx) => _CreateBatchSheet(
        onCreated: () => _loadBatches(silent: true),
      ),
    );
  }
}

class _StatusFilter extends StatelessWidget {
  final String label;
  final bool isSelected;
  final VoidCallback onTap;

  const _StatusFilter({
    required this.label,
    required this.isSelected,
    required this.onTap,
  });

  Color get _color {
    switch (label) {
      case 'ACTIVE':
        return AppTheme.neonCyan;
      case 'REVIEW':
        return AppTheme.neonYellow;
      case 'FAILED':
      case 'ALERT':
        return AppTheme.neonRed;
      case 'PASSED':
        return AppTheme.neonGreen;
      default:
        return AppTheme.neonCyan;
    }
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        margin: const EdgeInsets.only(right: 8, bottom: 8),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(20),
          color:
              isSelected ? _color.withValues(alpha: 0.15) : AppTheme.bgSurface,
          border: Border.all(
            color: isSelected ? _color : AppTheme.borderSubtle,
            width: isSelected ? 1.5 : 1,
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontFamily: 'Orbitron',
            fontSize: 10,
            color: isSelected ? _color : AppTheme.textMuted,
            letterSpacing: 0.8,
            fontWeight: isSelected ? FontWeight.w700 : FontWeight.normal,
          ),
        ),
      ),
    );
  }
}

class _BatchCard extends StatelessWidget {
  final Map<String, dynamic> batch;
  final VoidCallback onDelete;

  const _BatchCard({required this.batch, required this.onDelete});

  Color get _statusColor {
    switch (batch['status']) {
      case 'ACTIVE':
        return AppTheme.neonCyan;
      case 'REVIEW':
        return AppTheme.neonYellow;
      case 'FAILED':
      case 'ALERT':
        return AppTheme.neonRed;
      case 'PASSED':
        return AppTheme.neonGreen;
      default:
        return AppTheme.textMuted;
    }
  }

  @override
  Widget build(BuildContext context) {
    final stability = (batch['stability'] as num).toDouble();
    final risk = (batch['risk'] as num).toDouble();
    final riskColor = AppTheme.getRiskColor(risk);

    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: GlassCard(
        borderColor: _statusColor.withValues(alpha: 0.2),
        padding: const EdgeInsets.all(14),
        child: Column(
          children: [
            Row(
              children: [
                Container(
                  width: 4,
                  height: 48,
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(2),
                    color: _statusColor,
                    boxShadow: [
                      BoxShadow(
                          color: _statusColor.withValues(alpha: 0.4),
                          blurRadius: 6),
                    ],
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Text(
                            batch['batch_id']?.toString() ?? '',
                            style: const TextStyle(
                              fontFamily: 'Orbitron',
                              fontSize: 12,
                              color: AppTheme.textPrimary,
                              fontWeight: FontWeight.bold,
                              letterSpacing: 0.5,
                            ),
                          ),
                          const Spacer(),
                          Container(
                            padding: const EdgeInsets.symmetric(
                                horizontal: 8, vertical: 2),
                            decoration: BoxDecoration(
                              borderRadius: BorderRadius.circular(4),
                              color: _statusColor.withValues(alpha: 0.1),
                              border: Border.all(
                                  color: _statusColor.withValues(alpha: 0.4)),
                            ),
                            child: Text(
                              batch['status']?.toString() ?? '',
                              style: TextStyle(
                                fontFamily: 'Orbitron',
                                fontSize: 9,
                                color: _statusColor,
                                letterSpacing: 1,
                              ),
                            ),
                          ),
                          IconButton(
                            icon: const Icon(Icons.delete_outline,
                                color: AppTheme.neonRed, size: 18),
                            onPressed: onDelete,
                            padding: const EdgeInsets.only(left: 6),
                            constraints: const BoxConstraints(),
                          ),
                        ],
                      ),
                      const SizedBox(height: 4),
                      Text(
                        '${batch['drug']} · ${batch['form']}',
                        style: const TextStyle(
                          fontFamily: 'SpaceMono',
                          fontSize: 11,
                          color: AppTheme.textSecondary,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            const Divider(color: AppTheme.borderSubtle, height: 1),
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _BatchMetric(
                  label: 'STABILITY',
                  value: '${(stability * 100).toStringAsFixed(1)}%',
                  color: AppTheme.getStabilityColor(stability),
                ),
                Container(width: 1, height: 32, color: AppTheme.borderSubtle),
                _BatchMetric(
                  label: 'RISK',
                  value: '${(risk * 100).toStringAsFixed(0)}%',
                  color: riskColor,
                ),
                Container(width: 1, height: 32, color: AppTheme.borderSubtle),
                _BatchMetric(
                  label: 'SHELF LIFE',
                  value:
                      '${(batch['shelf_life'] as num).toStringAsFixed(1)}M',
                  color: AppTheme.neonCyan,
                ),
                Container(width: 1, height: 32, color: AppTheme.borderSubtle),
                _BatchMetric(
                  label: 'DATE',
                  value: batch['date']?.toString() ?? '',
                  color: AppTheme.textMuted,
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _BatchMetric extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _BatchMetric({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(
          value,
          style: TextStyle(
            fontFamily: 'Orbitron',
            fontSize: 12,
            color: color,
            fontWeight: FontWeight.bold,
          ),
        ),
        const SizedBox(height: 2),
        Text(
          label,
          style: const TextStyle(
            fontFamily: 'SpaceMono',
            fontSize: 8,
            color: AppTheme.textMuted,
            letterSpacing: 0.8,
          ),
        ),
      ],
    );
  }
}

class _CreateBatchSheet extends ConsumerStatefulWidget {
  final VoidCallback onCreated;
  const _CreateBatchSheet({required this.onCreated});

  @override
  ConsumerState<_CreateBatchSheet> createState() => _CreateBatchSheetState();
}

class _CreateBatchSheetState extends ConsumerState<_CreateBatchSheet> {
  final _drugController = TextEditingController();
  String _selectedForm = 'Tablet';
  double _strength = 400;
  double _drugLoad = 40;
  String _packaging = 'Blister';
  bool _submitting = false;

  @override
  void dispose() {
    _drugController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final drug = _drugController.text.trim();
    if (drug.isEmpty || _submitting) return;
    setState(() => _submitting = true);

    try {
      await ref.read(apiClientProvider).post('/batches/', data: {
        'drug_name': drug,
        'dosage_form': _selectedForm,
        'strength_mg': _strength,
        'drug_load_percent': _drugLoad,
        'batch_size_kg': 100.0,
        'packaging_type': _packaging,
        'status': 'active',
      });
      widget.onCreated();
      if (mounted) {
        Navigator.pop(context);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Batch created & synced across Web + App'),
            backgroundColor: AppTheme.neonGreen,
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        setState(() => _submitting = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Failed to create batch: $e'),
            backgroundColor: AppTheme.neonRed,
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        bottom: MediaQuery.of(context).viewInsets.bottom,
        left: 20,
        right: 20,
        top: 20,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            'CREATE NEW BATCH',
            style: TextStyle(
              fontFamily: 'Orbitron',
              fontSize: 16,
              color: AppTheme.neonCyan,
              letterSpacing: 1.5,
            ),
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _drugController,
            style: const TextStyle(
                color: AppTheme.textPrimary, fontFamily: 'SpaceMono'),
            decoration: const InputDecoration(
              labelText: 'DRUG NAME',
              hintText: 'e.g. Ibuprofen',
            ),
          ),
          const SizedBox(height: 14),
          Row(
            children: [
              Expanded(
                child: DropdownButtonFormField<String>(
                  value: _selectedForm,
                  dropdownColor: AppTheme.bgCard,
                  decoration: const InputDecoration(labelText: 'DOSAGE FORM'),
                  items: [
                    'Tablet',
                    'Capsule',
                    'Coated Tablet',
                    'Extended Release'
                  ]
                      .map((e) => DropdownMenuItem(
                          value: e,
                          child: Text(e,
                              style: const TextStyle(
                                  fontFamily: 'SpaceMono',
                                  fontSize: 12,
                                  color: AppTheme.textPrimary))))
                      .toList(),
                  onChanged: (v) => setState(() => _selectedForm = v!),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: DropdownButtonFormField<String>(
                  value: _packaging,
                  dropdownColor: AppTheme.bgCard,
                  decoration: const InputDecoration(labelText: 'PACKAGING'),
                  items: ['Blister', 'Alu-Alu', 'HDPE Bottle', 'Glass Bottle']
                      .map((e) => DropdownMenuItem(
                          value: e,
                          child: Text(e,
                              style: const TextStyle(
                                  fontFamily: 'SpaceMono',
                                  fontSize: 12,
                                  color: AppTheme.textPrimary))))
                      .toList(),
                  onChanged: (v) => setState(() => _packaging = v!),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Text('STRENGTH: ${_strength.round()} mg',
              style: const TextStyle(
                  fontFamily: 'SpaceMono',
                  fontSize: 11,
                  color: AppTheme.neonCyan)),
          Slider(
            value: _strength,
            min: 10,
            max: 1000,
            divisions: 99,
            onChanged: (v) => setState(() => _strength = v),
          ),
          Text('DRUG LOAD: ${_drugLoad.round()}%',
              style: const TextStyle(
                  fontFamily: 'SpaceMono',
                  fontSize: 11,
                  color: AppTheme.neonPurple)),
          Slider(
            value: _drugLoad,
            min: 5,
            max: 90,
            divisions: 85,
            onChanged: (v) => setState(() => _drugLoad = v),
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(
              onPressed: _submitting ? null : _submit,
              child: Text(_submitting ? 'CREATING...' : 'CREATE BATCH'),
            ),
          ),
          const SizedBox(height: 20),
        ],
      ),
    );
  }
}

class BatchDetailScreen extends StatelessWidget {
  final String batchId;
  const BatchDetailScreen({super.key, required this.batchId});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.bgDeep,
      appBar: AppBar(title: Text('BATCH $batchId')),
      body: const Center(
        child: Text('Batch Detail',
            style: TextStyle(color: AppTheme.textPrimary)),
      ),
    );
  }
}
