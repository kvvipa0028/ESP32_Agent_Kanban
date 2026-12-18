package com.deskagent.provision

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import com.deskagent.provision.ui.ProvisionScreen
import com.deskagent.provision.ui.ProvisionTheme
import com.deskagent.provision.ui.ProvisionViewModel

class MainActivity : ComponentActivity() {
    private val model: ProvisionViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            ProvisionTheme {
                ProvisionScreen(model)
            }
        }
    }
}
