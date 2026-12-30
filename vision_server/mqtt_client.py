"""Resilient MQTT client wrapper for Smart Parking barrier control."""

import paho.mqtt.client as mqtt


class BarrierMqttClient:
    def __init__(self, broker: str, port: int, topic_barrier: str) -> None:
        self.broker = broker
        self.port = port
        self.topic_barrier = topic_barrier
        self.connected = False
        self.client = mqtt.Client()
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    def _on_connect(self, client, userdata, flags, rc) -> None:
        self.connected = (rc == 0)

    def _on_disconnect(self, client, userdata, rc) -> None:
        self.connected = False

    def connect(self) -> None:
        try:
            self.client.connect(self.broker, self.port, 60)
            self.client.loop_start()
        except Exception as exc:
            print(f"[MQTT] Offline mode ({exc})")
            self.connected = False

    def publish_open(self) -> bool:
        if not self.connected:
            return False
        info = self.client.publish(self.topic_barrier, "OPEN")
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def close(self) -> None:
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:
            pass
