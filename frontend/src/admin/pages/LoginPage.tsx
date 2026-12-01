/**
 * 管理员登录页
 * 极简居中安全卡片：登录成功后把 csrf_token 存入内存并回调上层进入工作台
 */
import { LockOutlined, UserOutlined } from "@ant-design/icons";
import { App as AntdApp, Button, Card, Form, Input, Typography } from "antd";
import { useState } from "react";
import { adminLogin } from "../adminApi";

const { Title, Text } = Typography;

type LoginFormValues = {
  username: string;
  password: string;
};

export function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const [submitting, setSubmitting] = useState(false);
  const { message } = AntdApp.useApp();

  const handleFinish = async (values: LoginFormValues) => {
    setSubmitting(true);
    try {
      const session = await adminLogin(values.username.trim(), values.password);
      message.success(`欢迎回来，${session.username}`);
      onSuccess();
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
        alignItems: "center",
        justifyContent: "center",
        background: "#f5f5f5",
      }}
    >
      <Card style={{ width: 380 }} variant="borderless">
        <div style={{ textAlign: "center", marginBottom: 24 }}>
          <Title level={4} style={{ marginBottom: 4 }}>
            王牌对决管理后台
          </Title>
          <Text type="secondary">仅限管理员访问，操作全程留痕审计</Text>
        </div>
        <Form<LoginFormValues> layout="vertical" onFinish={handleFinish}>
          <Form.Item
            name="username"
            rules={[{ required: true, message: "请输入管理员用户名" }]}
          >
            <Input prefix={<UserOutlined />} placeholder="管理员用户名" autoFocus />
          </Form.Item>
          <Form.Item
            name="password"
            rules={[{ required: true, message: "请输入口令" }]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="口令" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
