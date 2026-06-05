#include <Adafruit_NeoPixel.h>

// ---------- LED strip ----------
#define NEOPIXEL_PIN        4
#define NUM_SECTIONS        6
#define LEDS_PER_SECTION    16
#define NUM_LEDS            (NUM_SECTIONS * LEDS_PER_SECTION)   // 96

Adafruit_NeoPixel strip(NUM_LEDS, NEOPIXEL_PIN, NEO_GRB + NEO_KHZ800);

static const uint32_t COLOR_DIM    = 0x141414;   // (20,20,20) idle white
static const uint32_t COLOR_BRIGHT = 0xFFFFFF;   // active section

// ---------- Hall sensors ----------
// Active-LOW: HIGH = no magnet, LOW = magnet latched.
const int hallPins[NUM_SECTIONS] = {13, 14, 25, 26, 27, 33};

// ---------- Switch gating ----------
static const unsigned long SWITCH_COOLDOWN_MS = 2000;

// 1..6 = the sensor we most recently emitted TRIG for. 0 = none yet (boot).
// The same sensor will NOT re-trigger until a different sensor latches in
// between -- this enforces "play once, then wait for a different magnet".
int lastTriggeredSensor = 0;
unsigned long lastSwitchMs = 0;
bool firstSwitch = true;

// LED cache so we only push to the strip when the picture actually changes.
int  lastLedSensor   = -1;
bool lastLedLatched  = false;

int currentStates[NUM_SECTIONS];

void renderLeds(int activeSensor1Based, bool activeLatched);

void setup() {
  Serial.begin(115200);

  for (int i = 0; i < NUM_SECTIONS; i++) {
    pinMode(hallPins[i], INPUT_PULLUP);
  }

  strip.begin();
  strip.setBrightness(100);
  renderLeds(0, false);

  Serial.println("READY");
}

void loop() {
  unsigned long now = millis();

  for (int i = 0; i < NUM_SECTIONS; i++) {
    currentStates[i] = digitalRead(hallPins[i]);
  }

  // Find a candidate: any sensor that is currently latched (LOW) AND isn't
  // the one we last played. State-based (not edge-based) so that a magnet
  // sitting through the cooldown window still gets serviced when the gate
  // re-opens. If multiple are latched, the highest-numbered scan wins
  // ("latest wins" by scan order).
  int candidate = 0;
  for (int i = 0; i < NUM_SECTIONS; i++) {
    if (currentStates[i] == LOW && (i + 1) != lastTriggeredSensor) {
      candidate = i + 1;
    }
  }

  // Cooldown: the first switch after boot bypasses it; subsequent switches
  // need at least SWITCH_COOLDOWN_MS since the previous TRIG was sent.
  if (candidate != 0 && (firstSwitch || (now - lastSwitchMs) >= SWITCH_COOLDOWN_MS)) {
    lastTriggeredSensor = candidate;
    lastSwitchMs        = now;
    firstSwitch         = false;
    Serial.print("TRIG:");
    Serial.println(lastTriggeredSensor);
  }

  // LED state: the lastTriggered section is bright only while its magnet is
  // still physically there. Once removed, everything goes back to dim. This
  // gives the visitor a visual cue that matches the magnet in hand, not the
  // distant Pi/video state.
  bool latched = (lastTriggeredSensor != 0) &&
                 (currentStates[lastTriggeredSensor - 1] == LOW);
  renderLeds(lastTriggeredSensor, latched);

  delay(5);
}

void renderLeds(int activeSensor1Based, bool activeLatched) {
  if (activeSensor1Based == lastLedSensor && activeLatched == lastLedLatched) {
    return;  // no change → skip the (slow-ish) strip.show()
  }
  lastLedSensor  = activeSensor1Based;
  lastLedLatched = activeLatched;

  for (int section = 0; section < NUM_SECTIONS; section++) {
    bool isBright = activeLatched && ((section + 1) == activeSensor1Based);
    uint32_t color = isBright ? COLOR_BRIGHT : COLOR_DIM;
    int start = section * LEDS_PER_SECTION;
    for (int j = 0; j < LEDS_PER_SECTION; j++) {
      strip.setPixelColor(start + j, color);
    }
  }
  strip.show();
}
