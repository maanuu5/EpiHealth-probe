package org.epihealth.probe.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

class PlannerApiClient {
    private val client = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .writeTimeout(10, TimeUnit.SECONDS)
        .build()

    private val jsonMedia = "application/json; charset=utf-8".toMediaType()

    private fun cleanUrl(baseUrl: String): String {
        val trimmed = baseUrl.trim().trimEnd('/')
        return if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "http://$trimmed"
        }
    }

    suspend fun checkHealth(baseUrl: String): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder()
                .url("${cleanUrl(baseUrl)}/health")
                .get()
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    throw IOException("HTTP ${resp.code}")
                }
                "Connected (HTTP ${resp.code})"
            }
        }
    }

    suspend fun fetchCities(baseUrl: String): Result<List<CityOption>> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder()
                .url("${cleanUrl(baseUrl)}/api/v1/cities")
                .get()
                .build()
            client.newCall(req).execute().use { resp ->
                val body = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException("HTTP ${resp.code}: $body")
                PlannerJson.parseCities(body)
            }
        }
    }

    suspend fun fetchPlan(
        baseUrl: String,
        request: PlanRequest,
        scenario: String
    ): Result<DailyPlanResponse> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = PlannerJson.gson.toJson(request).toRequestBody(jsonMedia)
            val req = Request.Builder()
                .url("${cleanUrl(baseUrl)}/api/v1/plan?scenario=$scenario")
                .post(payload)
                .build()
            client.newCall(req).execute().use { resp ->
                val body = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException("HTTP ${resp.code}: $body")
                PlannerJson.parsePlan(body)
            }
        }
    }

    suspend fun fetchFallback(
        baseUrl: String,
        request: FallbackRequest
    ): Result<FallbackOutcome> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = PlannerJson.gson.toJson(request).toRequestBody(jsonMedia)
            val req = Request.Builder()
                .url("${cleanUrl(baseUrl)}/api/v1/plan/fallback")
                .post(payload)
                .build()
            client.newCall(req).execute().use { resp ->
                val body = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException("HTTP ${resp.code}: $body")
                PlannerJson.parseFallback(body)
            }
        }
    }

    suspend fun submitBarrier(
        baseUrl: String,
        event: BarrierEvent
    ): Result<Boolean> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = PlannerJson.serializeBarrierEvent(event).toRequestBody(jsonMedia)
            val req = Request.Builder()
                .url("${cleanUrl(baseUrl)}/api/v1/barriers")
                .post(payload)
                .build()
            client.newCall(req).execute().use { resp ->
                val body = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) throw IOException("HTTP ${resp.code}: $body")
                PlannerJson.gson.fromJson(body, BarrierRecordResponse::class.java).recorded
            }
        }
    }
}
