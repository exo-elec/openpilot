#pragma once

// NGP-owned widgets. Kept out of selfdrive/ui/qt/widgets/controls.h so that file
// stays identical to upstream and UI rebases only touch NGP files.

#include <algorithm>
#include <cstdlib>
#include <string>

#include <QDoubleSpinBox>
#include <QSignalBlocker>
#include <QSpinBox>

#include "selfdrive/ui/qt/widgets/controls.h"

class ParamSpinBoxControl : public AbstractControl {
  Q_OBJECT
public:
  ParamSpinBoxControl(const QString &param, const QString &title, const QString &desc, const QString &icon,
                      int min, int max, int step, const QString &suffix = "", const QString &placeholder = "",
                      int default_value = 0) : AbstractControl(title, desc, icon), default_val(default_value) {
    key = param.toStdString();
    spin = new QSpinBox(this);
    spin->setRange(min, max);
    spin->setSingleStep(step);
    spin->setSuffix(suffix);
    spin->setSpecialValueText(placeholder);
    spin->setAlignment(Qt::AlignRight);
    spin->setStyleSheet(R"(
      QSpinBox {
        background-color: #393939;
        border-radius: 10px;
        padding: 5px 15px;
        font-size: 32px;
        color: #E4E4E4;
      }
    )");
    hlayout->addWidget(spin);

    refresh();

    QObject::connect(spin, QOverload<int>::of(&QSpinBox::valueChanged), [=](int v) {
      params.put(key, std::to_string(v));
    });
  }

  void refresh() {
    std::string param_val = params.get(key);
    int value = param_val.empty() ? default_val : atoi(param_val.c_str());
    const QSignalBlocker blocker(spin);
    spin->setValue(std::clamp(value, spin->minimum(), spin->maximum()));
  }

  void showEvent(QShowEvent *event) override {
    refresh();
  }

private:
  std::string key;
  int default_val;
  Params params;
  QSpinBox *spin;
};

class ParamDoubleSpinBoxControl : public AbstractControl {
  Q_OBJECT
public:
  ParamDoubleSpinBoxControl(const QString &param, const QString &title, const QString &desc, const QString &icon,
                            double min, double max, double step, const QString &suffix = "", const QString &placeholder = "",
                            double default_value = 0.0) : AbstractControl(title, desc, icon), default_val(default_value) {
    key = param.toStdString();
    spin = new QDoubleSpinBox(this);
    spin->setRange(min, max);
    spin->setSingleStep(step);
    spin->setSuffix(suffix);
    spin->setDecimals(1);
    spin->setSpecialValueText(placeholder);
    spin->setAlignment(Qt::AlignRight);
    spin->setStyleSheet(R"(
      QDoubleSpinBox {
        background-color: #393939;
        border-radius: 10px;
        padding: 5px 15px;
        font-size: 32px;
        color: #E4E4E4;
      }
    )");
    hlayout->addWidget(spin);

    refresh();

    QObject::connect(spin, QOverload<double>::of(&QDoubleSpinBox::valueChanged), [=](double v) {
      params.put(key, QString::number(v, 'f', 1).toStdString());
    });
  }

  void refresh() {
    std::string param_val = params.get(key);
    double value = param_val.empty() ? default_val : atof(param_val.c_str());
    const QSignalBlocker blocker(spin);
    spin->setValue(std::clamp(value, spin->minimum(), spin->maximum()));
  }

  void showEvent(QShowEvent *event) override {
    refresh();
  }

private:
  std::string key;
  double default_val;
  Params params;
  QDoubleSpinBox *spin;
};

class DefaultButtonParamControl : public ButtonParamControl {
  Q_OBJECT
public:
  DefaultButtonParamControl(const QString &param, const QString &title, const QString &desc, const QString &icon,
                            const std::vector<QString> &button_texts, int default_id = 0, const int minimum_button_width = 225)
      : ButtonParamControl(param, title, desc, icon, button_texts, minimum_button_width),
        default_key(param.toStdString()), default_idx(default_id) {
    applyDefaultIfEmpty();
  }

  void showEvent(QShowEvent *event) override {
    ButtonParamControl::showEvent(event);
    applyDefaultIfEmpty();
  }

private:
  void applyDefaultIfEmpty() {
    if (default_params.get(default_key).empty()) {
      setCheckedButton(default_idx);
    }
  }

  std::string default_key;
  Params default_params;
  int default_idx;
};
