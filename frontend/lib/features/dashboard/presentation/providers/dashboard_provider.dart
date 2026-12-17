import 'dart:async';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/constants/app_constants.dart';
import '../../../../core/network/realtime_sync_service.dart';
import '../../../../core/providers/auth_provider.dart';

class DashboardData {
  final double stabilityScore;
  final double shelfLifeMonths;
  final double shelfLifeUncertainty;
  final double degradationRisk;
  final double dissolutionRisk;
  final double environmentalRisk;
  final double confidence;
  final List<double> stabilityTimeline;
  final List<double> stabilityUpper;
  final List<double> stabilityLower;
  final List<AiInsight> aiInsights;
  final List<BatchSummary> recentBatches;
  final List<HistoryActivityItem> liveHistory;
  final bool llamaAvailable;
  final String llamaModel;
  final int connectedClients;

  DashboardData({
    required this.stabilityScore,
    required this.shelfLifeMonths,
    required this.shelfLifeUncertainty,
    required this.degradationRisk,
    required this.dissolutionRisk,
    required this.environmentalRisk,
    required this.confidence,
    required this.stabilityTimeline,
    required this.stabilityUpper,
    required this.stabilityLower,
    required this.aiInsights,
    required this.recentBatches,
    this.liveHistory = const [],
    this.llamaAvailable = false,
    this.llamaModel = 'llama3:latest',
    this.connectedClients = 0,
  });

  factory DashboardData.empty() {
    return DashboardData(
      stabilityScore: 0.0,
      shelfLifeMonths: 0.0,
      shelfLifeUncertainty: 0.0,
      degradationRisk: 0.0,
      dissolutionRisk: 0.0,
      environmentalRisk: 0.0,
      confidence: 0.0,
      stabilityTimeline: const [],
      stabilityUpper: const [],
      stabilityLower: const [],
      aiInsights: const [],
      recentBatches: const [],
      liveHistory: const [],
    );
  }

  factory DashboardData.fromJson(
    Map<String, dynamic> json, {
    List<HistoryActivityItem> liveHistory = const [],
  }) {
    final llama = json['llama_status'] is Map
        ? Map<String, dynamic>.from(json['llama_status'] as Map)
        : <String, dynamic>{};
    final clients = json['connected_clients'] is Map
        ? Map<String, dynamic>.from(json['connected_clients'] as Map)
        : <String, dynamic>{};

    return DashboardData(
      stabilityScore: ((json['stability_score'] ?? 0.0) as num).toDouble(),
      shelfLifeMonths: ((json['shelf_life_months'] ?? 0.0) as num).toDouble(),
      shelfLifeUncertainty:
          ((json['shelf_life_uncertainty'] ?? 0.0) as num).toDouble(),
      degradationRisk: ((json['degradation_risk'] ?? 0.0) as num).toDouble(),
      dissolutionRisk: ((json['dissolution_risk'] ?? 0.0) as num).toDouble(),
      environmentalRisk:
          ((json['environmental_risk'] ?? 0.0) as num).toDouble(),
      confidence: ((json['confidence'] ?? 0.0) as num).toDouble(),
      stabilityTimeline: (json['stability_timeline'] as List<dynamic>? ?? [])
          .map((e) => (e as num).toDouble())
          .toList(),
      stabilityUpper: (json['stability_upper'] as List<dynamic>? ?? [])
          .map((e) => (e as num).toDouble())
          .toList(),
      stabilityLower: (json['stability_lower'] as List<dynamic>? ?? [])
          .map((e) => (e as num).toDouble())
          .toList(),
      aiInsights: (json['ai_insights'] as List<dynamic>?)
              ?.map((e) => AiInsight.fromJson(Map<String, dynamic>.from(e)))
              .toList() ??
          [],
      recentBatches: (json['recent_batches'] as List<dynamic>?)
              ?.map((e) => BatchSummary.fromJson(Map<String, dynamic>.from(e)))
              .toList() ??
          [],
      liveHistory: liveHistory,
      llamaAvailable: llama['available'] == true,
      llamaModel: llama['model']?.toString() ?? 'llama3:latest',
      connectedClients: (clients['total'] as num?)?.toInt() ?? 1,
    );
  }
}

class AiInsight {
  final String title;
  final String description;
  final String severity;

  AiInsight({
    required this.title,
    required this.description,
    required this.severity,
  });

  factory AiInsight.fromJson(Map<String, dynamic> json) {
    return AiInsight(
      title: json['title']?.toString() ?? '',
      description: json['description']?.toString() ?? '',
      severity: json['severity']?.toString() ?? 'info',
    );
  }
}

class BatchSummary {
  final String batchId;
  final String formulation;
  final double stabilityScore;
  final double riskScore;
  final String status;

  BatchSummary({
    required this.batchId,
    required this.formulation,
    required this.stabilityScore,
    required this.riskScore,
    required this.status,
  });

  factory BatchSummary.fromJson(Map<String, dynamic> json) {
    return BatchSummary(
      batchId: json['batchId']?.toString() ?? '',
      formulation: json['formulation']?.toString() ?? '',
      stabilityScore: ((json['stabilityScore'] ?? 0.0) as num).toDouble(),
      riskScore: ((json['riskScore'] ?? 0.0) as num).toDouble(),
      status: json['status']?.toString() ?? 'PENDING',
    );
  }
}

class HistoryActivityItem {
  final String id;
  final String category;
  final String title;
  final String subtitle;
  final String badge;
  final String createdAt;

  HistoryActivityItem({
    required this.id,
    required this.category,
    required this.title,
    required this.subtitle,
    required this.badge,
    required this.createdAt,
  });

  factory HistoryActivityItem.fromJson(Map<String, dynamic> json) {
    return HistoryActivityItem(
      id: json['id']?.toString() ?? '',
      category: json['category']?.toString() ?? 'sync',
      title: json['title']?.toString() ?? '',
      subtitle: json['subtitle']?.toString() ?? '',
      badge: json['badge']?.toString() ?? 'SYNC',
      createdAt: json['created_at']?.toString() ?? '',
    );
  }
}

final dashboardProvider =
    AsyncNotifierProvider<DashboardNotifier, DashboardData>(
  DashboardNotifier.new,
);

class DashboardNotifier extends AsyncNotifier<DashboardData> {
  StreamSubscription<Map<String, dynamic>>? _syncSub;

  @override
  Future<DashboardData> build() async {
    final syncService = ref.read(realtimeSyncProvider.notifier);
    _syncSub?.cancel();
    _syncSub = syncService.events.listen((event) {
      final type = event['type']?.toString() ?? '';
      if (const {
        'batch_created',
        'batch_updated',
        'batch_deleted',
        'prediction_created',
        'simulation_completed',
        'report_generated',
        'chat_message',
        'dashboard_updated',
        'ai_retrained',
        'sync_connected',
      }.contains(type)) {
        loadDashboard(silent: true);
      }
    });

    ref.onDispose(() {
      _syncSub?.cancel();
    });

    return loadDashboard();
  }

  Future<DashboardData> loadDashboard({bool silent = false}) async {
    if (!silent) {
      state = const AsyncLoading();
    }

    try {
      final api = ref.read(apiClientProvider);
      final responses = await Future.wait([
        api.get(AppConstants.dashboardEndpoint),
        api.get('/sync/history', queryParams: {'limit': 15}).catchError(
          (_) => throw Exception('history_unavailable'),
        ),
      ]);
      final summaryResp = responses[0];
      List<HistoryActivityItem> liveHistory = [];
      try {
        final histData = responses[1].data;
        if (histData is Map && histData['items'] is List) {
          liveHistory = List<dynamic>.from(histData['items'] as List)
              .map((e) => HistoryActivityItem.fromJson(Map<String, dynamic>.from(e as Map)))
              .toList();
        }
      } catch (_) {}

      final data = DashboardData.fromJson(
        Map<String, dynamic>.from(summaryResp.data),
        liveHistory: liveHistory,
      );
      state = AsyncData(data);
      return data;
    } catch (_) {
      if (state.hasValue && silent) {
        return state.value!;
      }
      final emptyData = DashboardData.empty();
      state = AsyncData(emptyData);
      return emptyData;
    }
  }
}
