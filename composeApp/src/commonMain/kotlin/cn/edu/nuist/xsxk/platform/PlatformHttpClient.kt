package cn.edu.nuist.xsxk.data.remote

import io.ktor.client.HttpClient

expect fun createPlatformHttpClient(): HttpClient
