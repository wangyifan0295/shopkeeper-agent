/**
 * 管理员登录页
 * 居中安全卡片：登录成功后保存 csrf_token 到内存并进入管理工作台
 */
import { ArrowLeftOutlined, CrownOutlined, LockOutlined, UserOutlined } from "@ant-design/icons";
import { App as AntdApp, Button, Card, Form, Input, Typography } from "antd";
import { useState } from "react";
import { adminLogin } from "../adminApi";
import { navigatePath } from "../../lib/router";

const { Title, Text } = Typography;

type LoginFormValues = {
  username: string;
  password: string;
};

export function LoginPage({
  onSuccess,
}: {
  onSuccess: (username: string) => void;
}) {
  const [submitting, setSubmitting] = useState(false);
  const { message } = AntdApp.useApp();

  const handleFinish = async (values: LoginFormValues) => {
    setSubmitting(true);
    try {
      const session = await adminLogin(values.username.trim(), values.password);
      message.success(`欢迎回来，${session.username}`);
      onSuccess(session.username);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "登录失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        padding: 24,
        background:
          "radial-gradient(ellipse 80% 50% at 50% -10%, rgba(37, 99, 235, 0.10), transparent 70%), #f5f7fa",
      }}
    >
      <Card
        style={{
          width: "100%",
          maxWidth: 400,
          borderRadius: 14,
          boxShadow:
            "0 16px 36px -10px rgba(15, 23, 42, 0.10), 0 4px 10px -2px rgba(15, 23, 42, 0.04)",
        }}
      >
        <div style={{ textAlign: "center", marginBottom: 24 }}>
          <div
            style={{
              width: 44,
              height: 44,
              margin: "0 auto 12px",
              borderRadius: 12,
              background: "linear-gradient(135deg, #3b82f6, #1d4ed8)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "#fff",
              fontSize: 22,
            }}
          >
            <CrownOutlined />
          </div>
          <Title level={4} style={{ marginBottom: 4 }}>
            王牌对决 · 赛事管理后台
          </Title>
          <Text type="secondary">仅限授权管理员访问，写操作全程留痕审计</Text>
        </div>

        <Form<LoginFormValues>
          layout="vertical"
          size="large"
          onFinish={(values) => void handleFinish(values)}
        >
          <Form.Item
            label="管理员账号"
            name="username"
            rules={[{ required: true, message: "请输入管理员账号" }]}
          >
            <Input
              prefix={<UserOutlined style={{ color: "#94a3b8" }} />}
              placeholder="请输入管理员用户名"
              autoComplete="username"
              spellCheck={false}
              autoCapitalize="none"
              autoCorrect="off"
              enterKeyHint="next"
              autoFocus
            />
          </Form.Item>
          <Form.Item
            label="登录口令"
            name="password"
            rules={[{ required: true, message: "请输入登录口令" }]}
          >
            <Input.Password
              prefix={<LockOutlined style={{ color: "#94a3b8" }} />}
              placeholder="请输入登录口令"
              autoComplete="current-password"
              enterKeyHint="done"
            />
          </Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            block
            loading={submitting}
            style={{ marginTop: 4 }}
          >
            登录管理后台
          </Button>
        </Form>

        <div style={{ marginTop: 16, textAlign: "center" }}>
          <Button
            type="link"
            size="small"
            icon={<ArrowLeftOutlined />}
            onClick={() => {
              navigatePath("/");
            }}
          >
            返回前台数据工作台
          </Button>
        </div>
      </Card>
    </div>
  );
}
